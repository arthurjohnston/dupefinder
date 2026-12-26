#!/bin/bash
# One OpenAlex full-text batch: download the PDFs, import and measure the pairs, then the quick AI review of
# the real-overlap pairs. Steps and costs: OPENALEX_FULLTEXT.md.
#   general_index/gi_openalex_batch.sh NAME [MAX_REVIEW_COST]
# reads  data/openalex_NAME_pairs.csv      (one pair_id per line under a "pair_id" header)
#        data/openalex_NAME_downloads.tsv  (OpenAlex work id <TAB> file name gi_manual_import expects)
# writes data/openalex_fulltext_drop_NAME/ (PDFs; unmatched ones listed in its _unmatched.md),
#        data/openalex_NAME_review_pairs.tsv, logs in data/openalex_logs/NAME_{dl,import,review}.log
# Resumable: PDFs already downloaded are skipped, and gi_agent_review skips pairs it has reviewed.
set -u
NAME=${1:?usage: gi_openalex_batch.sh NAME [MAX_REVIEW_COST]}
MAX=${2:-40}
cd "$(dirname "$0")/.." || exit 1
D=general_index/data/openalex_fulltext_drop_$NAME
LOG=general_index/data/openalex_logs
PAIRS=general_index/data/openalex_${NAME}_pairs.csv
DL=general_index/data/openalex_${NAME}_downloads.tsv
mkdir -p "$D" "$LOG"
K=$(cat ~/.config/dupefinder/openalex_api_key)
echo "== download $(date)"
while IFS=$'\t' read -r W name; do
  f="$D/$name.pdf"; [ -s "$f" ] && continue
  curl -s -o "$f" -w "%{http_code} $W %header{x-ratelimit-prepaid-remaining-usd}\n" \
       "https://content.openalex.org/works/$W.pdf?api_key=$K"
done < "$DL" >> "$LOG/${NAME}_dl.log"
awk '$1!=200' "$LOG/${NAME}_dl.log" | wc -l | xargs echo "download failures:"
tail -1 "$LOG/${NAME}_dl.log"   # last column: OpenAlex credit left, in dollars
echo "== import $(date)"
.venv/bin/python3 general_index/gi_manual_import.py --drop "$D" --csv "$PAIRS" > "$LOG/${NAME}_import.log" 2>&1
grep -E "^matched|complete and moved|: real" "$LOG/${NAME}_import.log"
echo "== review list $(date)"
.venv/bin/python3 - "$PAIRS" "general_index/data/openalex_${NAME}_review_pairs.tsv" <<'PY'
import csv, sqlite3, sys
ids = [int(r["pair_id"]) for r in csv.DictReader(open(sys.argv[1]))]
db = sqlite3.connect("file:general_index/data/gi.sqlite3?mode=ro", uri=True)
out = set()
for i in range(0, len(ids), 900):
    ch = ids[i:i + 900]
    out |= set(db.execute(f"""select f.pair_lo, f.pair_hi from lead_details ld join fulltext f
                              on f.pair_lo = ld.pair_lo and f.pair_hi = ld.pair_hi
                              where f.ft_verdict = 'real overlap' and ld.pair_id in ({','.join('?' * len(ch))})""", ch))
with open(sys.argv[2], "w") as f:
    f.writelines(f"{a}\t{b}\n" for a, b in sorted(out))
print(len(out), "real-overlap pairs to review")
PY
echo "== review $(date)"
.venv/bin/python3 general_index/gi_agent_review.py --pair-list "general_index/data/openalex_${NAME}_review_pairs.tsv" \
  --max-cost "$MAX" > "$LOG/${NAME}_review.log" 2>&1
grep -E "^done|to review|stopp" "$LOG/${NAME}_review.log"
echo "== finished $(date)"
