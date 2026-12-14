package demodata

import (
	"fmt"
	"strings"

	"aiworkforce/backend/internal/officedoc"
)

// English practice sets (see departments.go): the same files, numbers and planted differences as the Spanish ones, in English.

const practiceBannerEN = "FICTIONAL SAMPLE DATA: it does not correspond to any real company, person or transaction."

const practicePrefixEN = "example_"

var deptGeneratorsEN = map[string]func(p Params) []File{
	"accounting":       genAccountingPracticeEN,
	"procurement":      genProcurementPracticeEN,
	"hr":               genHRPracticeEN,
	"sales":            genSalesPracticeEN,
	"support":          genSupportPracticeEN,
	"legal":            genLegalPracticeEN,
	"operations":       genOperationsPracticeEN,
	"marketing":        genMarketingPracticeEN,
	"it_support":       genITPracticeEN,
	"direction":        genDirectionPracticeEN,
	"treasury":         genTreasuryPracticeEN,
	"compliance_audit": genComplianceAuditPracticeEN,
	"quality_ehs":      genQualityEHSPracticeEN,
}

func practiceReadmeEN(files []File) string {
	var b strings.Builder
	b.WriteString("# Sample data to practice\n\n" + practiceBannerEN + "\n\n")
	b.WriteString("This folder is the \"practice mode\" of your department: use it to try every request of the first week without touching your real files. ")
	b.WriteString("Nothing here enters your department's reports or metrics, and it is removed in one go with \"Remove the sample data\".\n\n")
	b.WriteString("\"Today\" in this data is " + practiceNow + ".\n\n## What is here\n")
	for _, f := range files {
		if f.Input != "" {
			b.WriteString("- Step " + f.Input + ": `" + practicePrefixEN + strings.TrimPrefix(f.Name, practicePrefixEN) + "`\n")
		}
	}
	return b.String()
}

func mdDocEN(input, name, title string, lines ...string) File {
	return md(input, name, "# "+title+"\n\n"+practiceBannerEN+"\n\n"+strings.Join(lines, "\n")+"\n")
}

func bannerEN() officedoc.Block { return officedoc.Block{Type: "paragraph", Text: practiceBannerEN} }

// ---- Accounting ----

func genAccountingPracticeEN(p Params) []File {
	r0 := newRNG(p, "dept-accounting")
	suppliers := []string{"Northern Bolts", "Central Paper Co.", "Andes Logistics Services", "Total Cleaning", "Tech and Networks", "Ceiba Furniture", "Green Energy", "Integral Security"}
	type po struct {
		id, sup       string
		units, price  int
		recv          int
		invAmount     cents
		hasPO         bool
		poAmountCents cents
	}
	var pos []po
	for i := 0; i < 12; i++ {
		u := 10 + r0.Intn(90)
		pr := 1500 + r0.Intn(9000)
		pos = append(pos, po{id: fmt.Sprintf("PO-%04d", 2301+i), sup: suppliers[i%len(suppliers)], units: u, price: pr, recv: u, hasPO: true})
		pos[i].poAmountCents = cents(u * pr)
		pos[i].invAmount = pos[i].poAmountCents
	}
	for _, i := range []int{2, 6, 9} { // invoice amount differs from the purchase order
		pos[i].invAmount += cents(500 + r0.Intn(4000))
	}
	for _, i := range []int{4, 10} { // fewer units received than invoiced
		pos[i].recv -= 3 + r0.Intn(5)
	}
	oc := [][]string{r("po", "supplier", "units", "unit_price", "po_amount")}
	rec := [][]string{r("po", "units_received", "receipt_date")}
	inv := [][]string{r("invoice_no", "supplier", "po", "date", "subtotal", "vat_16", "total")}
	for i, x := range pos {
		oc = append(oc, r(x.id, x.sup, fmt.Sprint(x.units), fmtC(cents(x.price)), fmtC(x.poAmountCents)))
		rec = append(rec, r(x.id, fmt.Sprint(x.recv), fmt.Sprintf("2026-11-%02d", 3+i)))
		iva := frac(x.invAmount, 0.16)
		inv = append(inv, r(fmt.Sprintf("F-%05d", 8100+i), x.sup, x.id, fmt.Sprintf("2026-11-%02d", 5+i), fmtC(x.invAmount), fmtC(iva), fmtC(x.invAmount+iva)))
	}
	inv = append(inv, r("F-08113", "Delta Associated Consultants", "", "2026-11-28", "12500.00", "2000.00", "14500.00")) // no purchase order
	type mv struct {
		date, ref, concept string
		amt                cents
	}
	var common []mv
	for i := 0; i < 14; i++ {
		a := between(r0, 80_000, 2_400_000)
		if i%3 == 0 {
			a = -a
		}
		common = append(common, mv{fmt.Sprintf("2026-11-%02d", 2+i*2), fmt.Sprintf("REF%04d", 4100+i), []string{"Customer payment", "Supplier payment", "Bank fee", "Transfer"}[i%4], a})
	}
	bankOnly := []mv{{"2026-11-27", "REF9001", "Account maintenance fee", -4_500}, {"2026-11-28", "REF9002", "Interest earned", 1_820}, {"2026-11-29", "REF9003", "Direct debit not recorded", -38_900}, {"2026-11-30", "REF9004", "Unidentified deposit", 250_000}}
	ledgerOnly := []mv{{"2026-11-26", "CHQ0071", "Check 71 in transit", -120_000}, {"2026-11-27", "CHQ0072", "Check 72 in transit", -64_000}, {"2026-11-30", "DEP0310", "Deposit in transit", 310_000}}
	opening := cents(18_500_000)
	bank := [][]string{r("date", "reference", "description", "amount", "balance")}
	ledger := [][]string{r("date", "reference", "description", "amount")}
	bal := opening
	for _, m := range append(append([]mv{}, common...), bankOnly...) {
		bal += m.amt
		bank = append(bank, r(m.date, m.ref, m.concept, fmtC(m.amt), fmtC(bal)))
	}
	for _, m := range append(append([]mv{}, common...), ledgerOnly...) {
		ledger = append(ledger, r(m.date, m.ref, m.concept, fmtC(m.amt)))
	}
	accounts := []string{"Salaries and wages", "Office rent", "IT services", "Advertising", "Travel expenses", "Maintenance", "Professional fees", "Insurance", "Stationery", "Training", "Telephony", "Electricity", "Freight", "Software", "Cleaning"}
	bud := officedoc.Sheet{Name: "Budget vs actual", Columns: []officedoc.Column{{Header: "account"}, {Header: "budget", Type: officedoc.TypeCurrency}, {Header: "actual", Type: officedoc.TypeCurrency}, {Header: "variance", Type: officedoc.TypeCurrency}}}
	budCSV := [][]string{r("account", "budget", "actual", "variance")}
	for i, a := range accounts {
		b := between(r0, 4_000_000, 60_000_000)
		real := b + cents(float64(b)*(float64(i%5)-2)*0.045) + cents(r0.Intn(150_000))
		bud.Rows = append(bud.Rows, anyRow(a, float64(b)/100, float64(real)/100, float64(real-b)/100))
		budCSV = append(budCSV, r(a, fmtC(b), fmtC(real), fmtC(real-b)))
	}
	return []File{
		rowsCSV("1", "invoices_received.csv", inv),
		rowsCSV("2", "purchase_orders.csv", oc),
		rowsCSV("2", "goods_receipts.csv", rec),
		mdDocEN("3", "previous_close_checklist.md", "October close checklist (example)",
			"- [x] Reconcile bank accounts (owner: Marta Vélez, day 2)", "- [x] Book payroll and utilities accruals (Raúl Ortega, day 2)",
			"- [x] Close accounts payable and receive pending invoices (Ana Salgado, day 3)", "- [x] Depreciation and amortization (Raúl Ortega, day 3)",
			"- [ ] Intercompany reconciliation (Marta Vélez, day 4): left pending in October", "- [x] Budget variance review (Controller, day 4)",
			"- [x] Monthly taxes: prepare the calculation for review (Ana Salgado, day 5)", "- [x] Final close approval (Controller, day 6)", "",
			"Tax calendar for the month (example, **confirm with your advisor** the dates for your country): monthly tax return on the 17th; target accounting close: 6 business days."),
		officeFile("4", "budget_vs_actual.xlsx", officedoc.Doc{Title: "Budget vs actual, November (example)", Sheets: []officedoc.Sheet{bud}}),
		rowsCSV("4", "budget_vs_actual.csv", budCSV),
		rowsCSV("5", "bank_statement.csv", bank),
		rowsCSV("5", "bank_ledger.csv", ledger),
	}
}

// ---- Procurement ----

func genProcurementPracticeEN(p Params) []File {
	r0 := newRNG(p, "dept-procurement")
	type quote struct {
		sup      string
		lead     int
		pay      string
		warranty string
		unit     []int
	}
	items := []string{"Ergonomic chair model E2", "Adjustable desk 140 cm", "Metal 4-drawer filing cabinet"}
	qty := []int{40, 25, 12}
	quotes := []quote{
		{"Ceiba Furniture", 15, "30 days", "24 months", []int{2450, 4890, 1980}},
		{"Valley Offices", 22, "45 days", "12 months", []int{2290, 5120, 1850}},
		{"Andina Corporate Furniture", 10, "cash", "36 months", []int{2780, 4650, 2140}},
	}
	var out []File
	for i, q := range quotes {
		var total int
		var lines []string
		for k, it := range items {
			sub := qty[k] * q.unit[k]
			total += sub
			lines = append(lines, fmt.Sprintf("%s: %d units at %d each, subtotal %d", it, qty[k], q.unit[k], sub))
		}
		d := officedoc.Doc{Title: "Quote " + fmt.Sprintf("QT-%d", 7100+i) + " - " + q.sup, Blocks: []officedoc.Block{
			bannerEN(),
			{Type: "paragraph", Text: "Supplier: " + q.sup + ". Date: 2026-12-02. Offer valid for: 30 days."},
			{Type: "bullets", Items: lines},
			{Type: "paragraph", Text: fmt.Sprintf("Total before tax: %d. Delivery time: %d days. Payment terms: %s. Warranty: %s.", total, q.lead, q.pay, q.warranty)},
		}}
		out = append(out, officeFile("1", fmt.Sprintf("quote_%c_%s.pdf", 'a'+i, slug(q.sup)), d))
	}
	out = append(out,
		mdDocEN("2", "requisition.md", "Requisition REQ-0457 (example)",
			"- Requester: Julia Rendón, Operations (cost center 3100)", "- Need: 40 ergonomic chairs, 25 adjustable desks and 12 filing cabinets for the new plant, needed in 5 weeks.",
			"- Approved budget: 270,000 before tax.", "- Criteria requested by the department: minimum 24-month warranty, on-site delivery, installation included.", "- Suggested suppliers: those in the approved suppliers folder."),
	)
	contracts := [][]string{r("supplier", "category", "agreed_unit_price", "valid_until")}
	orders := [][]string{r("po", "supplier", "category", "unit_price", "units", "framework_contract")}
	cats := []struct {
		sup, cat string
		price    int
	}{{"Central Paper Co.", "letter paper, box of 10 reams", 890}, {"Total Cleaning", "disinfectant jug 20 l", 640}, {"Tech and Networks", "cat6 network cable 305 m", 2100}, {"Integral Security", "reflective vest", 185}}
	for _, c := range cats {
		contracts = append(contracts, r(c.sup, c.cat, fmt.Sprint(c.price), "2027-06-30"))
	}
	for i := 0; i < 10; i++ {
		c := cats[i%len(cats)]
		price, frame := c.price, "yes"
		sup := c.sup
		if i == 3 { // outside the contract: other supplier, no framework
			sup, frame = "Rapid Distributors", "no"
			price = c.price + 140
		}
		if i == 7 { // the contract supplier at a price above the agreed one
			price, frame = c.price+95, "yes"
		}
		orders = append(orders, r(fmt.Sprintf("PO-%04d", 3300+i), sup, c.cat, fmt.Sprint(price), fmt.Sprint(5+r0.Intn(40)), frame))
	}
	out = append(out, rowsCSV("3", "orders_of_the_month.csv", orders), rowsCSV("3", "framework_contracts.csv", contracts))
	open := [][]string{r("po", "supplier", "promised_date", "amount", "status", "owner")}
	for i := 0; i < 9; i++ {
		d := 2 + i*3
		open = append(open, r(fmt.Sprintf("PO-%04d", 3100+i*7), []string{"Ceiba Furniture", "Central Paper Co.", "Green Energy", "Andes Logistics Services"}[i%4], fmt.Sprintf("2026-12-%02d", d), fmtC(between(r0, 500_000, 9_000_000)), []string{"open", "partial", "open"}[i%3], []string{"Julia Rendón", "Pedro Alarcón"}[i%2]))
	}
	out = append(out, rowsCSV("4", "open_pos.csv", open))
	out = append(out, mdDocEN("5", "supplier_documents.md", "Andes Logistics Services file (example)",
		"- Tax status certificate: submitted, valid.", "- Tax compliance opinion: dated 2026-08-14 (usually required to be no more than 3 months old: confirm with your advisor).",
		"- Liability insurance policy: expires 2027-02-28.", "- Quality certification: expires 2026-12-31.", "- Confidentiality agreement: signed 2025-05-10, valid for 3 years.",
		"- Bank letter: **missing**.", "- Trade references: 2 of 3 submitted.", "- Registration in the supplier catalog: pending the missing documents."))
	return out
}

// ---- Human Resources ----

func genHRPracticeEN(p Params) []File {
	cv := func(name, years, edu, exp, skills string) string {
		return "- Name: " + name + "\n- Experience: " + years + " years\n- Education: " + edu + "\n- Background: " + exp + "\n- Tools: " + skills
	}
	sys := [][]string{r("system", "used_for", "affects_people", "decides_or_supports", "vendor", "human_oversight")}
	for _, s := range [][]string{
		r("Resume screening", "Ranks applications by fit with the position", "yes, candidates", "supports", "Fictional vendor Talentia", "A recruiter decides every step"),
		r("Internal policy assistant", "Answers questions about vacation and benefits", "yes, employees", "supports", "Agent platform", "Cites the policy; HR reviews doubtful cases"),
		r("Turnover analytics", "Predicts departures by area", "yes, employees", "supports", "Fictional vendor Datum", "Aggregated reports only"),
		r("Payroll support chat", "Answers questions about pay slips", "yes, employees", "supports", "Agent platform", "Payroll reviews every correction"),
	} {
		sys = append(sys, s)
	}
	cut := [][]string{r("item", "frequency", "cutoff_date", "payment_date", "owner"),
		r("Biweekly payroll", "biweekly", "2026-12-12", "2026-12-15", "Payroll"), r("Biweekly payroll", "biweekly", "2026-12-27", "2026-12-30", "Payroll"),
		r("Year-end bonus (depending on your country)", "annual", "2026-12-10", "2026-12-18", "Payroll"), r("Hires and terminations with social security", "per event", "5 business days from the event (confirm with your advisor)", "", "Personnel administration"),
		r("Month-end incident close", "monthly", "2026-12-24", "", "Personnel administration"), r("Monthly social security contribution", "monthly", "2027-01-17", "2027-01-17", "Payroll"),
	}
	return []File{
		mdDocEN("1", "job_profile.md", "Profile: Accounts Payable Analyst (example)",
			"- Area: Finance › Accounts payable. Reports to: AP Manager.", "- Mission: record and reconcile invoices from domestic suppliers and prepare the payment run.",
			"- Requirements: 2 years of experience in accounts payable; advanced spreadsheet skills; experience with reconciliations.", "- Desirable: experience with accounting systems; intermediate English.",
			"- Mode: hybrid, 3 days in the office. Approved salary range: 14,000 to 18,000 gross per month.", "- Important: the posting must use neutral language and show the salary range; do not ask about previous salary (confirm with your advisor the rule in your country)."),
		mdDocEN("2", "job_requirements.md", "Requirements to compare candidates (example)",
			"1. Experience in accounts payable (minimum 2 years).", "2. Bank or supplier reconciliations.", "3. Advanced spreadsheets.", "4. Availability for the monthly close.", "", "Rule: the comparable summary sheet rates each candidate against these requirements; **a recruiter decides**, never the agent. Data such as age, marital status or photo is not used."),
		mdDocEN("2", "resume_candidate_a.md", "Candidate A (fictional)", cv("Lucía Fernández Prado", "4", "Bachelor's degree in Accounting", "Accounts payable at a mid-sized distributor; supplier reconciliations", "advanced spreadsheets, accounting system, reconciliations")),
		mdDocEN("2", "resume_candidate_b.md", "Candidate B (fictional)", cv("Andrés Molina Rivas", "1", "Technical diploma in Administration", "Administrative assistant; invoice data entry", "intermediate spreadsheets")),
		mdDocEN("2", "resume_candidate_c.md", "Candidate C (fictional)", cv("Camila Soto Navarro", "7", "Bachelor's degree in Business Administration and master's in finance", "Head of treasury and AP at a manufacturer; monthly closes", "advanced spreadsheets, ERP, reconciliations, month-end close")),
		mdDocEN("3", "hr_policies.md", "Internal HR policies (example)",
			"## Vacation policy (POL-RH-03)", "Vacation is requested 15 days in advance from your manager. It can be split into periods of at least 3 days. The balance is available in the employee portal. The legal minimum days depend on the country: **confirm with your advisor**.",
			"", "## Hybrid work policy (POL-RH-07)", "Three days in the office and two remote per week, agreed with your manager. Health exceptions are handled with HR.",
			"", "## Travel expense policy (POL-FI-02)", "Trips are approved before buying. Lodging up to 1,800 per night in tier A cities and 1,300 elsewhere."),
		rowsCSV("3", "employee_questions.csv", [][]string{r("question"), r("How many days in advance do I need to request my vacation?"), r("Can I split my vacation into several periods?"), r("How many days can I work from home?"), r("How much lodging is reimbursed on a trip to a small city?")}),
		rowsCSV("4", "cutoff_dates.csv", cut),
		rowsCSV("5", "ai_systems_inventory.csv", sys),
		mdDocEN("5", "representation_note.md", "Note for the report to workers' representatives (example)",
			"In Spain, the obligation to inform the legal representation about algorithms or AI systems that affect employment decisions (art. 64.4.d of the Workers' Statute) is an example of a rule that **depends on the country and the collective agreement: confirm with your advisor** before using the draft."),
	}
}

// ---- Sales ----

func genSalesPracticeEN(p Params) []File {
	prices := [][]string{r("product", "description", "list_price", "max_discount_without_approval_pct")}
	for _, x := range []struct {
		n, d string
		pr   int
	}{{"Platform Pro License", "annual license for 25 users", 48000}, {"Analytics Module", "annual add-on", 18500}, {"Standard Implementation", "40 hours of consulting", 22000}, {"Premium Support", "24x7 annual support", 9500}} {
		prices = append(prices, r(x.n, x.d, fmt.Sprint(x.pr), "10"))
	}
	opps := [][]string{r("opportunity", "account", "stage", "amount", "expected_close", "last_activity", "days_without_activity")}
	for i, o := range []struct {
		n, c, e string
		m, days int
	}{{"2027 Renewal", "Brisa Hotel Group", "negotiation", 96000, 3}, {"License expansion", "Lomas Construction", "proposal", 54000, 21}, {"Analytics pilot", "Vértice Clinics", "qualification", 18500, 34}, {"Implementation phase 2", "Pampa Textiles", "proposal", 71000, 12}, {"New framework contract", "Delta Logistics", "negotiation", 128000, 27}, {"Premium Support", "Cima Foods", "qualification", 9500, 45}} {
		last := 15 - o.days
		var date string
		if last <= 0 {
			date = fmt.Sprintf("2026-11-%02d", 30+last)
		} else {
			date = fmt.Sprintf("2026-12-%02d", last)
		}
		opps = append(opps, r(fmt.Sprintf("OPP-%03d", 210+i), o.c, o.e, fmt.Sprint(o.m), fmt.Sprintf("2027-%02d-15", 1+i%3), date, fmt.Sprint(o.days)))
	}
	return []File{
		mdDocEN("1", "account_brisa_hotel_group.md", "Account: Brisa Hotel Group (example)",
			"- Sector: hospitality, 14 hotels in 3 countries. Customer since 2023.", "- Current contract: Platform Pro License, expires 2027-02-28. Annual billing: 96,000.",
			"- Contacts: Sofía Landa (COO, decision maker), Iván Prieto (IT, technical).", "- Last meeting (2026-12-10): they ask to expand to 40 users and ask about the analytics module; they are worried about the implementation time.",
			"- Open tickets: 1 of medium severity (report integration).", "- Risk: a competitor presented them an offer in November."),
		mdDocEN("2", "meeting_notes.md", "Meeting notes with Lomas Construction (example)",
			"Attendees: Marco Aguirre (purchasing), Daniela Rojas (site), our account executive and the presales engineer.", "- They want to expand from 25 to 60 users before March.", "- They ask for a volume discount; it must be reviewed with the sales director.", "- Our commitments: send the proposal on Friday and a demo of the analytics module the following Tuesday.", "- Their commitments: confirm budget and share the construction schedule."),
		mdDocEN("3", "call_transcript.md", "Call transcript with Vértice Clinics (example)",
			"Executive: Thank you for having us again. I understand the analytics pilot interests you.", "Customer: Yes, but first we have to review the patient data issue with the legal department. The budget is decided by the committee in January.",
			"Executive: What do you need for the committee to look at it?", "Customer: A proposal with a 3-month scope and a similar case from another clinic. We are about 600 people.", "Executive: I will send you both this week and we will schedule a call with legal for the first half of January.",
			"", "CRM fields to propose: stage, next step with date, decision maker, estimated budget, risks."),
		rowsCSV("4", "price_list.csv", prices),
		mdDocEN("4", "customer_requirements.md", "Lomas Construction requirements (example)",
			"- 60 Platform Pro users (they have 25 today).", "- Analytics Module included.", "- Standard Implementation (40 hours).", "- Premium Support.", "- Requested discount: 18%. **Example rule:** up to 10% is approved by the account executive; above that percentage it is approved by the sales director."),
		rowsCSV("5", "opportunities.csv", opps),
	}
}

// ---- Customer support ----

func genSupportPracticeEN(p Params) []File {
	tickets := [][]string{r("case", "customer", "subject", "message")}
	for i, t := range []struct{ c, a, m string }{
		{"Mariana Ibarra", "I can't download my invoice", "I log into my account and the button to download the November invoice does nothing. I need it for tomorrow."},
		{"La Esquina Store", "Duplicate charge", "I was charged twice for the monthly plan on the 3rd. I need a refund of one of them."},
		{"Rodolfo Pineda", "Change my account email", "I changed companies and want to change the email I log in with. How do I do it?"},
		{"Southern Pharmacies", "The app closes when opening reports", "Since yesterday's update, the application closes every time I open the reports module. We have 12 affected users."},
		{"Elena Quiroga", "I want to cancel the service", "I want to cancel my subscription at the end of the month. The chat did not answer me."},
		{"Central Hardware", "Question about the annual plan", "Does the annual plan include phone support? Is there a discount for paying in advance?"},
	} {
		tickets = append(tickets, r(fmt.Sprintf("CAS-%04d", 5200+i), t.c, t.a, t.m))
	}
	complaints := [][]string{r("complaint", "customer", "channel", "received_date", "internal_deadline_business_days", "status")}
	for i, c := range []struct {
		cl, ch, d string
		plazo     int
	}{{"Mariana Ibarra", "email", "2026-12-01", 15}, {"La Esquina Store", "web form", "2026-12-04", 15}, {"Southern Pharmacies", "phone", "2026-12-09", 10}, {"Elena Quiroga", "chat", "2026-12-11", 15}, {"Central Hardware", "email", "2026-11-20", 15}} {
		complaints = append(complaints, r(fmt.Sprintf("REC-%03d", 80+i), c.cl, c.ch, c.d, fmt.Sprint(c.plazo), "open"))
	}
	closed := [][]string{r("case", "topic", "customer_question", "solution_applied", "times_in_the_month")}
	for i, c := range []struct {
		t, q, s string
		n       int
	}{{"Invoices", "How do I download my invoice as PDF and XML?", "Billing menu > History > download icon; if it does not appear, regenerate it from support.", 14}, {"Access", "I don't receive the password reset email", "Check the spam folder and verify the email is written exactly as at sign-up; resend from the panel.", 9}, {"Payments", "I was charged twice", "Verify with the payment processor; if it is a duplicate, the second charge is refunded in 5 to 10 business days.", 6}} {
		closed = append(closed, r(fmt.Sprintf("CAS-%04d", 5000+i), c.t, c.q, c.s, fmt.Sprint(c.n)))
	}
	return []File{
		rowsCSV("1", "tickets.csv", tickets),
		mdDocEN("1", "knowledge_base.md", "Knowledge base (example)",
			"## KB-101 Downloading invoices", "Billing > History > download icon. If the button does not respond, clear the browser cache and try again; if it persists, escalate to Billing.",
			"", "## KB-102 Duplicate charges", "A duplicate charge is refunded in 5 to 10 business days after verifying with the payment processor. A refund is not promised until Billing confirms the duplicate.",
			"", "## KB-103 Changing the account email", "The change is made by the account administrator in Settings > Users. If they are the only administrator, identity is validated with the security team.",
			"", "## KB-104 Cancelling the service", "Cancellation is requested from Settings > Subscription or in writing; it applies at the end of the paid period. It is never cancelled without confirming with the account holder."),
		mdDocEN("2", "long_thread.md", "Thread of case CAS-5100 (example)",
			"**Mon 09:10, customer:** Since Friday I can't issue invoices, I get an error when stamping.", "**Mon 09:40, support:** Understood, I'm looking into it.", "**Mon 11:00, support:** I see your account's certificate has expired. You must renew it in your tax portal and upload it.",
			"**Mon 15:20, customer:** I renewed it but it's still the same.", "**Tue 09:05, support:** You uploaded the wrong key file. I'm sending you instructions.", "**Tue 12:30, customer:** I uploaded it correctly now, but it says the tax ID does not match.",
			"**Tue 16:00, support:** I'm checking with Billing.", "**Wed 10:15, Billing:** The account's tax ID had a digit entered wrong since sign-up; we corrected it.", "**Wed 10:40, customer:** It works, thanks. I lost two days of invoicing."),
		rowsCSV("3", "incoming_emails.csv", [][]string{r("email", "from", "text"),
			r("C-1", "pedro@ejemplo.test", "Urgent: I can't log into the system and I have a close today."), r("C-2", "ana@ejemplo.test", "I would like to know the prices of the plan for 50 users."),
			r("C-3", "luis@ejemplo.test", "I am going to file a formal complaint: I have been waiting three weeks for my refund."), r("C-4", "sara@ejemplo.test", "Suggestion: it would be useful to export reports to PDF."), r("C-5", "tomas@ejemplo.test", "I received a charge I don't recognize for 2,400.")}),
		rowsCSV("4", "complaints.csv", complaints),
		mdDocEN("4", "sample_deadlines.md", "Example internal deadlines",
			"These deadlines are only an example to practice. Legal deadlines for complaints **depend on each country and on the type of product: confirm with your advisor** and configure them in your department before using them.", "", "- Acknowledgment of receipt: 2 business days.", "- Substantive answer (example): 15 business days, 10 if the complaint is about a charge."),
		rowsCSV("5", "closed_cases.csv", closed),
	}
}

// ---- Legal ----

func genLegalPracticeEN(p Params) []File {
	repo := [][]string{r("contract", "counterparty", "type", "start", "expires", "auto_renewal", "notice_days", "early_termination_penalty")}
	for _, c := range []struct {
		n, cp, t, ini, v, ren string
		av                    int
		pen                   string
	}{
		{"Cleaning services", "Total Cleaning", "services", "2024-02-01", "2027-01-31", "yes", 60, "2 months of service"},
		{"Payroll software license", "Digital Payrolls", "license", "2023-12-15", "2026-12-14", "yes", 90, "none"},
		{"Office lease", "Park Properties", "lease", "2022-03-01", "2027-02-28", "no", 120, "6 months of rent"},
		{"Confidentiality agreement with Delta", "Delta Logistics", "NDA", "2025-05-10", "2028-05-09", "no", 0, "none"},
		{"Equipment maintenance", "Tech and Networks", "services", "2025-03-01", "2027-03-01", "yes", 45, "1 month of service"},
		{"Freight transport", "Andes Logistics Services", "services", "2025-04-01", "2027-03-14", "yes", 30, "none"},
	} {
		repo = append(repo, r(c.n, c.cp, c.t, c.ini, c.v, c.ren, fmt.Sprint(c.av), c.pen))
	}
	ops := [][]string{r("date", "customer", "transaction", "amount", "payment_method")}
	for i := 0; i < 8; i++ {
		m := 85_000 + i*47_300
		ops = append(ops, r(fmt.Sprintf("2026-11-%02d", 2+i*3), []string{"Lomas Construction", "Faro Investments", "Individual (equipment sale)", "Brisa Hotel Group"}[i%4], []string{"equipment sale", "service", "equipment sale", "service"}[i%4], fmt.Sprint(m), []string{"transfer", "cash", "transfer", "check"}[i%4]))
	}
	return []File{
		officeFile("1", "received_nda.docx", officedoc.Doc{Title: "Confidentiality agreement between Ceiba Industries and Nortec Solutions (example)", Blocks: []officedoc.Block{
			bannerEN(),
			{Type: "heading", Level: 2, Text: "1. Definition of confidential information"},
			{Type: "paragraph", Text: "Confidential information is everything that one party discloses to the other, by any means, including what is not marked as confidential."},
			{Type: "heading", Level: 2, Text: "2. Term and survival"},
			{Type: "paragraph", Text: "The agreement lasts five years and the confidentiality obligations survive its termination indefinitely."},
			{Type: "heading", Level: 2, Text: "3. Obligations of the receiving party"},
			{Type: "paragraph", Text: "The receiving party will use the information only to evaluate the business relationship and may share it with its employees, advisors and subcontractors without notice."},
			{Type: "heading", Level: 2, Text: "4. Governing law and jurisdiction"},
			{Type: "paragraph", Text: "The agreement is governed by the laws of a country other than that of Ceiba Industries and disputes will be resolved in the courts of the counterparty."},
			{Type: "heading", Level: 2, Text: "5. Indemnification"},
			{Type: "paragraph", Text: "The receiving party will indemnify without limit for any direct or indirect damage arising from the breach."},
		}}),
		mdDocEN("1", "nda_playbook.md", "NDA playbook (example)",
			"| Clause | Acceptable position | Traffic light |", "|---|---|---|", "| Definition | Only marked or reasonably confidential information | red if it covers everything without limit |", "| Term | Up to 3 years; survival up to 5 years | yellow if the term exceeds 3 years |",
			"| Subcontractors | Only with notice and equivalent obligations | red if there is no notice |", "| Law and jurisdiction | Our law or a neutral one | red if it is the counterparty's without Legal's agreement |", "| Indemnification | Limited to direct damages and capped | red if unlimited |",
			"", "This playbook is an example; the real positions are defined by your legal team and the rules of each country **require you to confirm with your advisor**."),
		mdDocEN("2", "signed_services_contract.md", "Maintenance services contract (example)",
			"Between Ceiba Industries and Tech and Networks.", "- Clause 3: term of 24 months from March 1, 2025, with automatic renewal for 12-month periods unless notice is given 45 days in advance.", "- Clause 7: penalty for early termination of one month of service.",
			"- Clause 9: service level: response within 4 business hours; if missed twice in a month, a 5% discount on the monthly fee.", "- Clause 11: governing law is that of Ceiba Industries."),
		rowsCSV("3", "contract_repository.csv", repo),
		mdDocEN("4", "internal_policies.md", "Internal policies (example)",
			"## Gifts and hospitality policy (POL-CU-02)", "Courtesy hospitality of up to 100 per occasion may be accepted and must be recorded in the gift register. Never in cash.", "",
			"## Conflict of interest policy (POL-CU-05)", "Everyone must declare in writing any relationship with suppliers or customers. Declarations are reviewed every year."),
		mdDocEN("4", "internal_question.md", "Internal question received (example)", "A supplier invited us to a soccer game with tickets worth 180 each. Can we accept? We are in the process of renewing their contract."),
		rowsCSV("5", "transactions_of_the_month.csv", ops),
		mdDocEN("5", "transaction_report_note.md", "Note on the transaction report (example)",
			"Reports of transactions above a certain amount (for example, for anti-money-laundering) have **thresholds, formats and dates that depend on the country and the type of activity: confirm with your advisor**. In this example the agent only groups the month's transactions and flags those that would need review."),
	}
}

// ---- Operations ----

func genOperationsPracticeEN(p Params) []File {
	r0 := newRNG(p, "dept-operations")
	deliveries := [][]string{r("order", "customer", "committed_date", "status", "risk_reason", "value")}
	for i, d := range []struct{ c, e, m string }{
		{"Cima Foods", "in transit", ""}, {"Pampa Textiles", "delayed", "truck broke down, rescheduled for tomorrow"}, {"Southern Pharmacies", "pending picking", "40 units of SKU-1105 missing"},
		{"Lomas Construction", "in transit", ""}, {"Brisa Hotel Group", "held", "incomplete customs documentation"}, {"Delta Logistics", "pending picking", "supplier 5 days late"}, {"Vértice Clinics", "delivered", ""},
	} {
		deliveries = append(deliveries, r(fmt.Sprintf("ORD-%05d", 9100+i), d.c, fmt.Sprintf("2026-12-%02d", 14+i%4), d.e, d.m, fmt.Sprint(20_000+r0.Intn(180_000))))
	}
	stock := [][]string{r("sku", "description", "on_hand", "sales_last_90_days", "unit_cost")}
	for i := 0; i < 20; i++ {
		sales := int(float64(5000)/float64(i+1)) + r0.Intn(40)
		stock = append(stock, r(fmt.Sprintf("SKU-%04d", 1100+i), fmt.Sprintf("Sample item %02d", i+1), fmt.Sprint(20+r0.Intn(600)), fmt.Sprint(sales), fmt.Sprintf("%d.%02d", 5+r0.Intn(180), r0.Intn(100))))
	}
	fc := [][]string{r("sku", "forecast_demand_month", "confirmed_orders", "opening_inventory", "planned_production_or_purchase")}
	for i := 0; i < 6; i++ {
		fc = append(fc, r(fmt.Sprintf("SKU-%04d", 1100+i), fmt.Sprint(800-i*90), fmt.Sprint(500-i*70), fmt.Sprint(300+r0.Intn(200)), fmt.Sprint(400+r0.Intn(300))))
	}
	master := [][]string{r("supplier", "supplier_sku", "description", "unit", "contact_email")}
	master = append(master,
		r("Northern Bolts", "TN-100", "Hex bolt 1/2 in", "piece", "sales@bolts.ejemplo.test"),
		r("Northern Bolts Inc.", "TN-100", "Hex bolt 1/2 in", "piece", ""),
		r("Central Paper Co.", "PC-210", "Letter paper box of 10 reams", "box", "orders@paper.ejemplo.test"),
		r("Central Paper Co.", "PC-211", "", "box", "orders@paper.ejemplo.test"),
		r("Green Energy", "EV-001", "12 V battery pack", "pack", ""),
		r("GreenEnergy", "EV-001", "12V battery pack", "pack", "contact@greenenergy.ejemplo.test"),
		r("Total Cleaning", "LT-040", "Disinfectant 20 l", "", "sales@cleaning.ejemplo.test"))
	return []File{
		rowsCSV("1", "deliveries_and_orders.csv", deliveries),
		mdDocEN("2", "shipping_order.md", "Shipping order SO-2210 (example)",
			"- Origin: Querétaro plant. Destination: Monterrey distribution center. Departure date: 2026-12-16.", "- Carrier: Andes Logistics Services (10 t truck).", "- Goods: 640 boxes of letter paper (12 t), 25 pallets.", "- Declared value: 410,000.",
			"", "The transport document required by each country (for example, a waybill or electronic control document) and its fields **depend on the route and the regulations in force: confirm with your advisor**. The agent only prepares the draft; a person reviews it."),
		rowsCSV("3", "stock_and_sales.csv", stock),
		rowsCSV("4", "forecast_and_plan.csv", fc),
		rowsCSV("5", "supplier_and_sku_master.csv", master),
	}
}

// ---- Marketing ----

func genMarketingPracticeEN(p Params) []File {
	metrics := [][]string{r("campaign", "channel", "spend", "impressions", "clicks", "conversions")}
	for _, m := range []struct {
		c, ch   string
		i, n, k int
		v       int
	}{{"Aurora Launch", "paid search", 42000, 610000, 18300, 410}, {"Aurora Launch", "social media", 28000, 1250000, 22400, 190}, {"Aurora Launch", "email", 3500, 84000, 6100, 330}, {"Year End", "paid search", 36000, 480000, 11200, 260}, {"Year End", "social media", 24000, 980000, 9800, 110}, {"Year End", "email", 3000, 79000, 4300, 240}} {
		metrics = append(metrics, r(m.c, m.ch, fmt.Sprint(m.i), fmt.Sprint(m.n), fmt.Sprint(m.k), fmt.Sprint(m.v)))
	}
	mentions := [][]string{r("date", "source", "text")}
	for i, t := range []string{"I loved the service at Ceiba Industries, they solved my question in minutes.", "I have been waiting a week for an answer from Ceiba Industries, very disappointing.", "I saw the new Aurora ad, is it true it saves 40% energy?", "Good product but shipping took twice as long as promised.", "Ceiba Industries sponsors the local tournament, great for the community.", "Support asked me for my details three times, terrible."} {
		mentions = append(mentions, r(fmt.Sprintf("2026-12-%02d", 8+i), []string{"social media", "forum", "social media", "review", "local press", "review"}[i], t))
	}
	return []File{
		mdDocEN("1", "campaign_plan.md", "First quarter campaign plan (example)",
			"1. **Aurora Launch** (January to March): email, social media, paid search and press release. Goal: 1,200 demos requested.", "2. **Customer anniversary** (February): newsletter and social media. Goal: 300 early renewals.",
			"3. **Educational content** (all quarter): one blog post per week and one video per month.", "- Channels: email, social media, blog and press. Owner: Valeria Ortiz. Legal review for every piece with figures or comparisons."),
		mdDocEN("2", "brand_manual.md", "Brand manual (example)",
			"- Tone: friendly, clear and jargon-free; short sentences.", "- Allowed terms: \"solution\", \"team\", \"customers\". Forbidden terms: \"the best\", \"guaranteed\", \"revolutionary\", \"number one\".", "- The logo is not stretched or used on low-contrast backgrounds.",
			"- No comparisons with other brands by name.", "- Every figure needs an approved source in the claims folder."),
		mdDocEN("2", "piece_to_review.md", "Piece: social media ad (example)",
			"**Aurora, the revolutionary system that guarantees saving 40% of the energy in your home.**", "It is better than any other brand on the market and thousands of families already use it. Buy today and get guaranteed results from the first month!"),
		rowsCSV("3", "campaign_metrics.csv", metrics),
		rowsCSV("4", "mentions_of_the_week.csv", mentions),
		mdDocEN("5", "ai_generated_text.md", "Blog post text (AI-generated draft, example)",
			"## Five habits to reduce energy consumption at home", "Turning off standby devices, making use of natural light, checking window insulation, using temperature timers and comparing consumption month to month help reduce the bill without changing your routines.",
			"", "Internal notes: draft written with the help of AI; reviewed by Valeria Ortiz on 2026-12-14; intended for the public blog in a European Union country (the notice for AI-generated content and its dates **depend on the country: confirm with your advisor**)."),
	}
}

// ---- IT and help desk ----

func genITPracticeEN(p Params) []File {
	r0 := newRNG(p, "dept-it")
	tickets := [][]string{r("ticket", "requester", "summary")}
	for i, t := range []struct{ s, r string }{
		{"Rafael Núñez", "I can't connect to the VPN from home since yesterday."}, {"Beatriz Cano", "I need read-only access to the Finance folder for the close."},
		{"Sales Team", "The 3rd floor printer doesn't print and 8 people are waiting."}, {"Hugo Paredes", "I received an email asking for my bank password, it looks fake."},
		{"Marina Solís", "My laptop shuts down by itself when it's in the docking station."}, {"Management", "The reporting system is down for the whole company."}, {"Ismael Torres", "Can you install the design software on my computer?"},
	} {
		tickets = append(tickets, r(fmt.Sprintf("TKT-%05d", 31000+i), t.s, t.r))
	}
	month := [][]string{r("ticket", "category", "priority", "opened", "first_response_min", "resolved_hours", "resolution_sla_hours", "reopened")}
	sla := map[string]int{"P1": 4, "P2": 8, "P3": 24, "P4": 72}
	for i := 0; i < 30; i++ {
		pr := []string{"P3", "P3", "P2", "P4", "P3", "P1"}[i%6]
		res := 1 + r0.Intn(int(float64(sla[pr])*1.3)+1)
		month = append(month, r(fmt.Sprintf("TKT-%05d", 30500+i), []string{"access", "hardware", "network", "software", "account"}[i%5], pr, fmt.Sprintf("2026-11-%02d", 1+i%28), fmt.Sprint(5+r0.Intn(90)), fmt.Sprint(res), fmt.Sprint(sla[pr]), []string{"no", "no", "no", "yes"}[i%4]))
	}
	return []File{
		rowsCSV("1", "tickets.csv", tickets),
		mdDocEN("2", "long_ticket_thread.md", "Ticket TKT-30871: slow email (example)",
			"**Day 1, 08:30, user:** Email takes a long time to open since Monday.", "**Day 1, 10:00, support:** I restarted the client and cleared the cache; try again.", "**Day 1, 16:20, user:** Still the same.",
			"**Day 2, 09:00, support:** I see the mailbox is 48 GB; that is the recommended limit.", "**Day 2, 11:30, support:** I archived old emails in the online archive. Please test.", "**Day 2, 14:00, user:** Better but sometimes it freezes.",
			"**Day 3, 10:10, network:** There is packet loss on the floor 2 switch; we are scheduling the port change.", "**Day 3, 17:40, network:** Port changed; the user confirms it works now."),
		mdDocEN("3", "resolved_ticket.md", "Resolved ticket TKT-30622: VPN won't connect (example)",
			"- Symptom: the VPN client shows \"connection timed out\".", "- Cause: the user's computer clock was off and the certificate was being rejected.", "- Solution: enable automatic time sync and reconnect.", "- Resolution time: 25 minutes. It happens 3 times a month."),
		mdDocEN("4", "engineer_notes.md", "Engineer's notes: renew the portal certificate (example)",
			"go into the certificate server, generate the request with the portal name, send it to the issuing authority (takes about 1 hour), install the new certificate on the load balancer, careful: do not restart during business hours, test by opening the portal from outside, if it fails put back the previous certificate that is saved in the backups folder, notify the help desk."),
		rowsCSV("5", "tickets_of_the_month.csv", month),
	}
}

// ---- Direction and PMO ----

func genDirectionPracticeEN(p Params) []File {
	proj := [][]string{r("project", "owner", "progress_pct", "expected_progress_pct", "budget_spent_pct", "next_milestone", "milestone_date", "risk")}
	for _, x := range [][]string{
		r("New Querétaro plant", "Julia Rendón", "62", "70", "68", "Machinery installation", "2027-01-20", "Delay in machinery delivery"),
		r("ERP migration", "Rodrigo Salinas", "40", "40", "38", "End-to-end test", "2027-02-10", "Master data not cleaned"),
		r("Compliance program", "Elena Castro", "85", "80", "70", "Internal audit", "2027-01-15", ""),
		r("Aurora Launch", "Valeria Ortiz", "55", "75", "80", "Launch campaign", "2027-01-31", "Spending ahead of progress"),
	} {
		proj = append(proj, x)
	}
	okr := [][]string{r("objective", "key_result", "target", "actual", "unit")}
	for _, x := range [][]string{
		r("Grow with current customers", "Annual customer retention", "92", "90", "%"), r("Grow with current customers", "Revenue from expansions", "4500000", "3900000", "pesos"),
		r("Operate efficiently", "Accounting close days", "6", "7", "days"), r("Operate efficiently", "On-time deliveries", "95", "93", "%"), r("Attract talent", "Average time to hire", "35", "41", "days"),
	} {
		okr = append(okr, x)
	}
	commitments := [][]string{r("minutes", "commitment", "owner", "due_date", "status")}
	for _, x := range [][]string{
		r("Committee 2026-10-28", "Deliver the plant contingency plan", "Julia Rendón", "2026-11-15", "pending"),
		r("Committee 2026-10-28", "Present the ERP budget", "Rodrigo Salinas", "2026-11-10", "done"),
		r("Committee 2026-11-18", "Define the master data owner", "Marta Vélez", "2026-12-01", "pending"),
		r("Committee 2026-11-18", "Review the discount policy", "Sales director", "2026-12-10", "pending"),
		r("Committee 2026-12-02", "Send the launch communication plan", "Valeria Ortiz", "2026-12-20", "pending"),
	} {
		commitments = append(commitments, x)
	}
	return []File{
		mdDocEN("1", "long_document.md", "2027 expansion strategy report (example)",
			"## 1. Market summary", "According to the internal market study (annex A, p. 4), the mid-sized customer segment grew 12% in 2026 and represents 38% of revenue.", "",
			"## 2. Capacity", "Annex B (p. 9) estimates that the current plant will reach 94% utilization in the second quarter of 2027. The new Querétaro plant (62% progress) adds 40% capacity.", "",
			"## 3. Risks", "The machinery delay could move the plant opening to the third quarter (annex C, p. 2). The report has no estimate of the cost of the delay.", "",
			"## 4. Decision requested", "Approve the additional investment of 12 million to speed up the arrival of the machinery and confirm the opening in the second quarter."),
		mdDocEN("2", "committee_transcript.md", "Transcript of the executive committee of December 2 (example)",
			"Attendees: Elena (general management), Rodrigo (IT), Valeria (marketing), Julia (operations), Marta (finance).", "",
			"Elena: Let's start with the ERP. Rodrigo, how are we doing?", "Rodrigo: On track, but we need someone to take responsibility for the master data.", "Elena: Marta, can you take it? We agreed, Marta takes charge and confirms next week.",
			"Julia: The Querétaro machinery is delayed. If we don't approve the advance by the 20th at the latest, we open in the third quarter.", "Elena: Marta, prepare the impact of the advance. And Julia, send me the contingency plan.",
			"Valeria: For the launch I need the communication plan approved; I'll send it before Christmas.", "Elena: Agreed. We set the 20th as the deadline for everything."),
		rowsCSV("3", "minutes_commitments.csv", commitments),
		rowsCSV("4", "project_status.csv", proj),
		rowsCSV("5", "quarter_okrs.csv", okr),
		mdDocEN("5", "management_request.md", "Management request (example)",
			"Prepare the package for the board of January 20: agenda, a summary of each item with its decision, status of the OKRs and of the four projects, and the additional investment in the plant. Deliverable as a document (the final presentation is built by a person)."),
	}
}
