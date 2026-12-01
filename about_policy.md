#### What it is

The Store Associate Assistant answers store policy and procedure questions asked in plain English. An associate types a question such as "How long does a customer have to get a price adjustment?" and gets a short answer within a few seconds, with the exact policy section it came from.

It is built for store associates, who field policy questions all day, and for the managers they would otherwise interrupt. When the assistant isn't sure, or the topic is sensitive, it doesn't guess. It hands the question to the right person.

#### The business problem

Verdi's rules are spread across 11 handbooks, policies and memos. Associates either stop a manager or guess, and a wrong guess on returns, cash handling or safety costs money, upsets customers or puts someone at risk.

| Who | Today | With the assistant |
| --- | --- | --- |
| Store associates | Search documents or interrupt a manager | A cited answer in seconds, or a handoff to the right person |
| Store managers | Answer the same questions again and again | Only the questions that need a person reach them, with context attached |
| Policy owners | No view of what associates can't find | A ranked list of questions the documents don't answer |

#### What it does

Each answer comes with:

- **A short written answer**, using only Verdi's own documents.
- **A citation for every fact**, such as *Returns policy §4.1*, which opens the policy text it points to.
- **A confidence label**: high confidence answers are shown as they are; medium confidence answers say "confirm with your manager"; when it isn't sure, no answer is shown and the question goes to a person.

#### How it works

1. **Search** finds the policy sections that best match the question, by keywords and by meaning, so "are heels ok" finds the footwear rule. A newer memo always replaces the older rule, and associates never see manager-only documents.
2. **Write**: the AI (Azure OpenAI) answers from the top 8 sections only and cites each fact.
3. **Check**: a second, separate AI step must find policy words that support each statement. A rule for variances "over $20" can't be applied to a $12 shortage. An answer that fails the check is not shown.
4. **Hand off** when needed: the question goes to the **Manager inbox**, and the reply appears in the associate's chat.

Some topics always reach a person, even when the policy covers them:

| Topic | Goes to |
| --- | --- |
| Harassment or discrimination, pay, accommodation or leave | Human Resources |
| Injury | Store manager ("call 911" shown first) |
| Threats, violence or possible theft | Loss Prevention |

#### How well it works

The assistant is tested against 46 questions written to catch the risky cases: replaced rules, numbers near a limit, manager-only content, hidden instructions in a document, and sensitive topics. In the latest run it passed all 46, with no confidently wrong answers, in under 3 seconds on average. The first run passed 38; the failures showed what to fix. Results and run history are on the **Assistant insights** page.

#### Cost

AI usage costs well under a cent per question (an answer plus its check). At 40 questions a day in each of the 10 stores, that is roughly $70 to $120 a month. These are estimates from prompt sizes at Azure's published prices.

#### Scope and limits

- **Demonstration, not production.** The policy documents are synthetic. There is no sign-in yet: the role and store are demo switches.
- **Answers come only from Verdi's documents.** It doesn't use general knowledge, so it hands off anything the policies don't cover.
- **Numbers near a limit are the hardest case.** The check catches a rule that doesn't apply most of the time, not every time, and the evaluation tracks this.
- **Records reset on the demo host.** Handoffs and the question log start empty after a restart; production would keep them in a database for audit.
- **Works offline for demos.** Offline mode shows the best matching policy section word for word, still cited, with no Azure call.
