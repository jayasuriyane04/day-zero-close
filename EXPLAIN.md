# How the close works

**What gets counted?** A sale enters on its dispatch day. We remove identical invoice rows, add shipping and check store credit against the order system. An order paid in two ways has two tenders. Both must clear for the order to close.

**What proves receipt?** A payment provider may group hundreds of transactions in one deposit. The app subtracts refunds and fees from the batch and checks the result against a specific bank line. It verifies every statement page, including internal transfers in the balance check. Internal transfers cannot prove customer payment.

**How are other paths handled?** Store cash needs an order line, a balanced store day, a confirmed pickup and the bank deposit. Couriers need a parcel and remittance record. When the partner supplies no bank reference, the partner, exact batch value and date window must identify a unique candidate. A returned parcel requires no collection.

**Why wait?** A missing file can explain a missing deposit. The app shows the date and missing source. An overdue shortage with available evidence goes into exceptions. Franchise wallet collections have no direct bank proof in this build.

**Who can write?** The guard checks the proposed allocation against the normalized records. A unique, exact bank match can be posted. A reviewer may record a decision, but the review itself never supplies evidence. An attempted change to a signed period is refused.

**What do the agents do?** They work locally. One groups exceptions and drafts a follow-up. Another checks the cited identifiers and supported finding. The monitor compares runs. Previous reviews help with similar cases without changing the accounting result.

**What was tested?** We changed copies of July input files and compared results with a clean run. Eleven of twelve blind checks returned the exact expected status and reason. The remaining amount change was blocked under a fee reason. No injected unsafe case closed. Shared evidence created extra holds, so the queue still needs judgment.
