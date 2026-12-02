package officedoc

import (
	"fmt"
	"strconv"
	"strings"
)

// Arithmetic formulas (QA 2026-12-01: a cash-flow sheet needs "=B2-C2" and "=E2+D3", and only SUM/AVERAGE over a
// range existed, so agents wrote fixed numbers). Grammar, nothing else:
//
//	expr   := term (('+'|'-') term)*
//	term   := factor (('*'|'/') factor)*
//	factor := number | ref | FUNC '(' ref ':' ref ')' | '(' expr ')' | '-' factor
//	FUNC   := SUM | AVERAGE | MIN | MAX
//
// Refs are cells of the same sheet (no "Sheet!", no external references, no other functions), so there is no way to
// reach DDE, hyperlinks or another file. A formula may write to an empty cell of a numeric column or beside the
// table, never over a value the document already gives; circular references are refused.

type fnode struct {
	op         byte // 'n' number, 'r' ref, 'f' function, '+', '-', '*', '/', 'u' unary minus
	num        float64
	c, r       int // ref (0-based column, 1-based sheet row)
	c2, r2     int // range end for functions
	fn         string
	left, right *fnode
}

type fparser struct {
	s   string
	i   int
	err error
}

func parseArith(text string) (*fnode, error) {
	p := &fparser{s: text}
	n := p.expr()
	if p.err == nil && p.i != len(p.s) {
		p.err = fmt.Errorf("unexpected %q", p.s[p.i:])
	}
	if p.err != nil {
		return nil, p.err
	}
	return n, nil
}

func (p *fparser) expr() *fnode {
	n := p.term()
	for p.err == nil && p.i < len(p.s) && (p.s[p.i] == '+' || p.s[p.i] == '-') {
		op := p.s[p.i]
		p.i++
		n = &fnode{op: op, left: n, right: p.term()}
	}
	return n
}

func (p *fparser) term() *fnode {
	n := p.factor()
	for p.err == nil && p.i < len(p.s) && (p.s[p.i] == '*' || p.s[p.i] == '/') {
		op := p.s[p.i]
		p.i++
		n = &fnode{op: op, left: n, right: p.factor()}
	}
	return n
}

func (p *fparser) factor() *fnode {
	if p.err != nil {
		return nil
	}
	if p.i >= len(p.s) {
		p.err = fmt.Errorf("incomplete formula")
		return nil
	}
	switch ch := p.s[p.i]; {
	case ch == '(':
		p.i++
		n := p.expr()
		if p.err == nil && (p.i >= len(p.s) || p.s[p.i] != ')') {
			p.err = fmt.Errorf("missing )")
		}
		p.i++
		return n
	case ch == '-':
		p.i++
		return &fnode{op: 'u', left: p.factor()}
	case ch >= '0' && ch <= '9' || ch == '.':
		start := p.i
		for p.i < len(p.s) && (p.s[p.i] >= '0' && p.s[p.i] <= '9' || p.s[p.i] == '.') {
			p.i++
		}
		v, err := strconv.ParseFloat(p.s[start:p.i], 64)
		if err != nil {
			p.err = fmt.Errorf("bad number %q", p.s[start:p.i])
		}
		return &fnode{op: 'n', num: v}
	case ch >= 'A' && ch <= 'Z':
		start := p.i
		for p.i < len(p.s) && (p.s[p.i] >= 'A' && p.s[p.i] <= 'Z' || p.s[p.i] >= '0' && p.s[p.i] <= '9') {
			p.i++
		}
		word := p.s[start:p.i]
		if p.i < len(p.s) && p.s[p.i] == '(' {
			switch word {
			case "SUM", "AVERAGE", "MIN", "MAX":
			default:
				p.err = fmt.Errorf("function %s is not allowed", word)
				return nil
			}
			p.i++
			end := strings.IndexByte(p.s[p.i:], ')')
			if end < 0 {
				p.err = fmt.Errorf("missing )")
				return nil
			}
			a, b, ok := strings.Cut(p.s[p.i:p.i+end], ":")
			c1, r1, ok1 := parseRef(a)
			c2, r2, ok2 := parseRef(b)
			if !ok || !ok1 || !ok2 {
				p.err = fmt.Errorf("%s needs one range like B2:B7", word)
				return nil
			}
			p.i += end + 1
			if c1 > c2 {
				c1, c2 = c2, c1
			}
			if r1 > r2 {
				r1, r2 = r2, r1
			}
			return &fnode{op: 'f', fn: word, c: c1, r: r1, c2: c2, r2: r2}
		}
		c, r, ok := parseRef(word)
		if !ok {
			p.err = fmt.Errorf("%q is not a cell of this sheet", word)
			return nil
		}
		return &fnode{op: 'r', c: c, r: r}
	}
	p.err = fmt.Errorf("unexpected %q", p.s[p.i:])
	return nil
}

// refs lists the cells a formula reads.
func (n *fnode) refs(out *[][2]int) {
	if n == nil {
		return
	}
	switch n.op {
	case 'r':
		*out = append(*out, [2]int{n.r, n.c})
	case 'f':
		for r := n.r; r <= n.r2; r++ {
			for c := n.c; c <= n.c2; c++ {
				*out = append(*out, [2]int{r, c})
			}
		}
	}
	n.left.refs(out)
	n.right.refs(out)
}

func (n *fnode) eval(val func(r, c int) (float64, error)) (float64, error) {
	switch n.op {
	case 'n':
		return n.num, nil
	case 'r':
		return val(n.r, n.c)
	case 'u':
		v, err := n.left.eval(val)
		return -v, err
	case 'f':
		var sum, mn, mx float64
		cnt := 0
		for r := n.r; r <= n.r2; r++ {
			for c := n.c; c <= n.c2; c++ {
				v, err := val(r, c)
				if err != nil {
					return 0, err
				}
				if cnt == 0 || v < mn {
					mn = v
				}
				if cnt == 0 || v > mx {
					mx = v
				}
				sum += v
				cnt++
			}
		}
		switch n.fn {
		case "AVERAGE":
			if cnt == 0 {
				return 0, nil
			}
			return sum / float64(cnt), nil
		case "MIN":
			return mn, nil
		case "MAX":
			return mx, nil
		}
		return sum, nil
	}
	a, err := n.left.eval(val)
	if err != nil {
		return 0, err
	}
	b, err := n.right.eval(val)
	if err != nil {
		return 0, err
	}
	switch n.op {
	case '+':
		return a + b, nil
	case '-':
		return a - b, nil
	case '*':
		return a * b, nil
	}
	if b == 0 {
		return 0, fmt.Errorf("division by zero")
	}
	return a / b, nil
}
