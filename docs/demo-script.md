# tracr: 3-minute demo script

Before recording: start the dashboard (`uvicorn api.main:app --port 8000`), open http://localhost:8000 at full screen, and use a fresh decisions file so every case shows "Not reviewed":

```bash
TRACR_DECISIONS=/tmp/demo.sqlite uvicorn api.main:app --port 8000
```

Times are a guide. Say the lines in your own words; the clicks matter more.

---

## 0:00 to 0:20: the problem

**Screen:** Overview.

**Say:** "Scammers move stolen money through other people's accounts, called money mules, splitting and merging it so no single payment looks wrong. tracr reads a bank's payments, follows the actual rupees from account to account, and hands an investigator ready-made cases with the evidence and the innocent explanations it checked."

## 0:20 to 0:50: the overview

**Point at:** the line under the title, then the four numbers, then "Does it work?".

**Say:** "This is two months of a synthetic bank: 4,895 accounts and 1.4 lakh payments, with fraud we planted and innocent look-alikes like a payroll company and a chit fund. tracr found 36 cases. An account is only High when two different families of checks agree. On test data the models never saw, it found all 11 planted rings and put none of the 24 look-alikes at High."

**Click:** "Review next case".

## 0:50 to 1:50: a case (the heart of the demo)

**Open:** case C003 (use "Next case" or the queue if the button opened another one).

**Say:** "This case has 16 accounts. The graph reads left to right like the money did: victims on the left, mule accounts in the middle, and the exit on the right. The blue arrows are money tracr traced hop by hop, first in, first out, the way a queue works."

**Click:** the red account A01764 in the middle of the graph.

**Say:** "For every account it says why: money passed straight on within an hour, part of a 4-hop chain, a tight group whose money stays inside. Each reason is tied to payment IDs. It also lists the innocent explanations it checked, and here neither fits."

**Click:** "Why did the AI score it?"

**Say:** "The AI model's own reasons, from SHAP, so nothing is a black box."

**Click:** a blue payment in the payments table (for example T0096925), then point at the timeline.

**Say:** "Every payment, when, and on which channel. The burst on 10 November is the chain: about 1.8 lakh rupees passing through eight accounts in under an hour."

## 1:50 to 2:15: the decision

**Click:** "Pattern confirmed, escalate", type a short note, click "Save decision".

**Say:** "A person always decides. The score means review priority, not guilt. The decision is saved, and the queue updates."

**Click:** "Case queue" in the sidebar. Point at "Escalated 1".

## 2:15 to 2:35: rings

**Click:** "Rings", then the first group, then "Money loops" and the first loop.

**Say:** "tracr also finds tight groups of accounts after removing busy hubs like big shops, and money that comes back to where it started. Being in a group raises priority, but never flags anyone on its own."

## 2:35 to 3:00: proof

**Click:** "Evaluation".

**Say:** "We compared three systems and removed one part at a time. Without time order, it finds 2 rings out of 11 instead of 11; without FIFO tracing, 9. We also ran it on IBM's public dataset of 4.5 million payments: tracing, measurements and the AI take about two minutes on one machine. Everything here is open source, and the README lists our assumptions and limitations."

**End on:** the "Rings found by each system" chart.

---

## If something goes wrong

- **A page says "Couldn't load this":** the server isn't running. Start it again with the command at the top.
- **A case is already marked:** you used the real decisions file. Restart with `TRACR_DECISIONS=/tmp/demo2.sqlite`.
- **The graph looks cramped:** click "Fit to view" at its top right.
