#!/bin/bash
# source slot.sh ; acquire_slot ; ... ; release_slot   (max $MAXSLOTS concurrent container runs, default 3)
SLOTDIR=/tmp/mymlflow-testrig-slots; mkdir -p $SLOTDIR; MAXSLOTS=${MAXSLOTS:-3}
acquire_slot() { while :; do for i in $(seq 1 $MAXSLOTS); do
  if mkdir "$SLOTDIR/s$i" 2>/dev/null; then echo $$ > "$SLOTDIR/s$i/pid"; SLOT=$i; trap release_slot EXIT; return; fi
  p=$(cat "$SLOTDIR/s$i/pid" 2>/dev/null); [ -n "$p" ] && ! kill -0 "$p" 2>/dev/null && rm -rf "$SLOTDIR/s$i"; done; sleep 5; done; }
release_slot() { [ -n "${SLOT:-}" ] && rm -rf "$SLOTDIR/s$SLOT"; SLOT=; }
# one heavy node run at a time (tsc/vite need ~3 GB)
acquire_node() { while ! mkdir "$SLOTDIR/node" 2>/dev/null; do p=$(cat "$SLOTDIR/node/pid" 2>/dev/null); [ -n "$p" ] && ! kill -0 "$p" 2>/dev/null && rm -rf "$SLOTDIR/node"; sleep 5; done; echo $$ > "$SLOTDIR/node/pid"; trap 'release_slot; rm -rf "$SLOTDIR/node"' EXIT; }
# priority: runs with PRIO=1 go first; normal runs wait while any priority run is waiting
_prio_wait() { [ "${PRIO:-0}" = 1 ] && return 1; for f in "$SLOTDIR"/prio-*; do [ -e "$f" ] || continue; p=${f##*prio-}; kill -0 "$p" 2>/dev/null && return 0 || rm -f "$f"; done; return 1; }
acquire_slot() { [ "${PRIO:-0}" = 1 ] && touch "$SLOTDIR/prio-$$"
  while :; do if ! _prio_wait; then for i in $(seq 1 $MAXSLOTS); do
    if mkdir "$SLOTDIR/s$i" 2>/dev/null; then echo $$ > "$SLOTDIR/s$i/pid"; SLOT=$i; rm -f "$SLOTDIR/prio-$$"; trap release_slot EXIT; return; fi
    p=$(cat "$SLOTDIR/s$i/pid" 2>/dev/null); [ -n "$p" ] && ! kill -0 "$p" 2>/dev/null && rm -rf "$SLOTDIR/s$i"; done; fi; sleep 5; done; }
