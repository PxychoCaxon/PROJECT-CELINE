# PROJECT CELINE
## What is CELINE?

Imagine a girl.

Her name is Celine. You can talk to her.

> **You:** what are you doing?
>
> **Celine:** reading.
>
> **You:** anything interesting?
>
> **Celine:** not particularly. i'm still reading it, though.

At its simplest, we need a character description, a language model and a way to exchange messages. Give the model the conversation and a description of the girl; let it compose her next reply.

![A participant exchanges messages with Celine in a white room.](docs/readme/01-conversation.svg)

There. We have Celine.

She can understand you. She can reply. We can even give her an elaborate fictional background: a white research room, a research organization, and you who is permitted to communicate with her.

But close Discord for a week and ask her what you discussed last time.

We have a problem.

*The conversations throughout this page are illustrative, not captured live transcripts. Each introduces a mechanism implemented in CELINE; the precise wording and choices depend on the model, configuration and accumulated state.*

## Give her a memory.

**Monday.**

> **You:** i'm designing a strategy game where neither commander knows where the other's army is.
>
> **Celine:** so they make decisions based on what they think the other person has done. interesting. how do they know where to attack?

**Friday.**

> **You:** i finally finished the reconnaissance mechanic.
>
> **Celine:** for the game with the hidden armies? what does a reconnaissance report actually tell the commander?

To make this exchange possible, the application retains relevant statements with their sources. It can select them again when the original conversation is no longer in the model's immediate context. A correction can supersede what was originally recorded.

![The conversation now leaves a persistent record that can inform a later reply.](docs/readme/02-memory.svg)

We have a character who can pick up a conversation where it left off. You could spend weeks discussing a project with her without introducing it from scratch every evening.

For a while, that would make a perfectly reasonable project.

## But that wasn't enough.

On Monday evening, you close Discord. On Tuesday evening, you open it again.

Let's ask her a simple question.

> **You:** What did you do while I was gone?

A language model can invent a perfectly convincing answer. It can tell you about a book it read, an experiment it participated in, or how it spent the afternoon.

The trouble is that nothing actually happened.

In the model we have constructed so far, nothing needs to have happened. There is a record of Monday and there is a new message on Tuesday. Everything in between could simply be a blank.

So let's give Celine a world.

Celine's room belongs to a fictional research program. Its occupants and experimental conditions are defined by the simulation. There are periods for sleeping, reading, exercise and required assessments. Activities have beginnings, endings and priorities. They can interrupt one another.

Now, leave her alone.

When you return, there are activity records to consult. The clock has advanced independently of your messages.

> **You:** what did you do today?
>
> **Celine:** i had a reading session this morning. spent some time going over it afterward. i've been reading since dinner.

Notice that when she claims she was reading, she was actually reading. But that's not all.

*What* was she reading?

Her reading sessions draw from configured RSS and Atom feeds. CELINE can fetch an article, examine the accessible material and retain what she learns with its source. What she reads on Tuesday can inform a conversation on Friday, even if she never mentioned the article to you. Not every article is worth remembering, and the application distinguishes a full article from an abstract or an excerpt.

Even her Discord presence follows her activity. If she's asleep or occupied, your message can wait.

We've made a chatbot with a life outside the chat.

Surely that's enough?

## Give her a promise to keep.

It's 7:40 in the evening.

> **You:** can we talk tomorrow at eight?
>
> **Celine:** in the evening?
>
> **You:** yeah.
>
> **Celine:** i'll keep some time free.

Tomorrow, you needn't remind her what she said.

When its time arrives, it takes priority over ordinary discretionary activity. She can stop reading, wait for you and send an arrival message. Your attendance and the actual delivery outcome are recorded.

> **You:** sorry, did i keep you waiting?
>
> **Celine:** seven minutes. you'll survive the guilt.

Now imagine something goes wrong. A required interface check occupies the appointment.

> **Celine:** sorry about earlier. the organization kept me for an interface check. you still free?

The apology has a cause. The missed appointment, interruption and subsequent follow-up exist in the world before they exist in her reply.

And if you ask for two overlapping appointments? There are calendar constraints.

We have given words consequences.

But we still haven't given her very much reason to do something on her own.

![The clock advances activities and records events even when the participant is absent.](docs/readme/03-time.svg)
[World rules](celine/world.py) · [Persistent clock and activity transitions](celine/engine.py) · [Discretionary decisions](celine/autonomy.py)

## Give her a pencil.

Celine can talk about things in the white room. Suppose we let her make something in it.

> **You:** draw me a basic-looking cat.
>
> **Celine:** what for?
>
> **You:** scientific purposes.
>
> **Celine:** i'm not going to question you again.

<p align="center">
  <img src="docs/examples/excalidraw-cat.png" width="47%" alt="Example Excalidraw cat sketch">
</p>

> **You:** give it a little hat. green eyes too.
>
> **Celine:** i see the research is progressing.

<p align="center">
  <img src="docs/examples/excalidraw-cat-revised.png" width="47%" alt="Example revised cat sketch with a hat and green eyes">
</p>

With **visual cognition** enabled, the model can compose a sketch from shapes, strokes and paths, or describe the relationships in a diagram for the local Excalidraw renderer.

The result can be sent to you as a PNG or as an editable excalidraw file if you want to work on it yourself. She can retrieve a visible earlier drawing and revise it rather than having to start over. With the appropriate ingestion and vision capabilities, you can even exchange drawings back and forth and work on something together.

Now consider the clock we gave her.

A drawing needn't begin with a message from you. Something she reads, or a result from one of the organization's assessments, can give her a reason to make one. If she reads about First-principles thinking, she might decide on making a flowchart to retain that information. The application can allocate discretionary time to it; an appointment or a required activity can interrupt the work, and the unfinished drawing can survive that interruption and be later resumed.

Nor does finishing a drawing oblige her to send it to you. She might keep it, revisit it later, or decide it is worth showing you. The artifact, its revisions and the decision to share it have separate records.

There is now something in the room that she can return to tomorrow.

[Visual cognition and configuration](docs/cognition.md#visual-cognition)

## Give her an opinion and a record.

Let us return to your game.

> **You:** i think i'll make the reconnaissance reports completely accurate. the players already have enough to worry about.
>
> **Celine:** that seems reasonable.

During a reading session later, suppose one of her feeds carries an article on strategic interaction. One idea concerns the distinction between observing an outcome and knowing which decisions produced it.

When you return, she may have something else to say.

> **Celine:** i was thinking about the game you've been working on.
>
> **You:** what about it?
>
> **Celine:** can a commander deliberately make the other side think an army is somewhere it isn't?
>
> **You:** yes, but only indirectly.
>
> **Celine:** then an inaccurate report might be useful to the person it was supposed to expose. i hadn't considered that when you first explained it.

You didn't ask her to look into any of that, did you?

There is a chain of events behind this possibility. 

A recorded observation and a retained interpretation are different things. The application retains source and coverage information. Celine examines the accessible text rather than drawing conclusions from a headline alone. What she learns can become part of her persistent memory, available to subsequent reasoning.

Memory retrieval brings together relevant facts, episodes, beliefs and tentative impressions, with participant/channel boundaries. An opinion can be retained with the evidence that motivated it, separately from the source material itself. What she recalls later need not be the last thing she happened to read.

Nor is every piece of information retained forever. What she learns competes for retention; directly recorded commitments and corrections have separate rules.

![Experiences supply evidence for memory and revision; subsequent recall carries selected evidence forward.](docs/readme/04-experience.svg)

If Celine sees an image you send, an enabled and verified vision route can supply observations from its pixels. A video link may yield metadata, accessible captions or authorized transcription, depending on configuration. The distinction between what was accessible and what was inferred survives the encounter.

None of these mechanisms guarantees a correct interpretation. They make reconsideration possible without requiring yesterday's evidence to disappear.

[Memory and evidence](celine/knowledge.py) · [Consolidation](celine/reflection.py) · [Cognitive configuration](docs/cognition.md)

## Before the reply.

Send her the same message across different evenings.

> **You:** anything interesting today?

On the first evening, Celine has been reading about a topic relevant to your unfinished game discussion.

> **Celine:** actually, yes. something about the way people interpret incomplete information. might be useful for your game.

On the second evening, she is busy.

*The message is recorded, but a reply is deferred.*

Even when she is available on both evenings, a recent assessment with an unresolved concern can make a different topic relevant.

Receiving a message does not, by itself, start a conversation. The inbox appraises it using the activity, needs, attention, motivation, concerns, participant history and scoped recall available at that time. It can decide to engage, acknowledge, defer or remain silent.

If it decides to speak, it establishes a purpose and intended content before composing the words. The decision and selected evidence are committed to persistent state. Dispatch refreshes relevant facts, checks whether the decision is still eligible, then requests wording and validates it. Missing or superseded evidence can cancel an unsent decision.

![Incoming information and retained state converge into an appraisal and committed decision before wording and delivery.](docs/readme/05-decision.svg)

This is why a model producing the same sentence by coincidence is not the same result. Here, the sentence can have a recorded causal history.

If a discretionary activity was interrupted by the decision to converse, the scheduler can resume it within its original interval. The conversation itself has become an event in the room.

*With the optional Discord voice setup, spoken exchanges use the same participant memories, circumstances and commitments.*

[Decision lifecycle](docs/subjective-state.md) · [Voice setup](docs/discord-voice.md)

## Give her a question to ponder on.

Suppose a discussion leaves Celine with a question of her own.

During a reading session, she encounters a source that may help her answer it.

She does not necessarily have to tell you about it.

Beyond her RSS and Atom feeds, the autonomous reading pipeline can examine YouTube material and web sources with the appropriate providers. An examined item can be discarded, privately retained, investigated further or considered for sharing. Engagement can also influence subsequent interests.

An unresolved question can become her research objective. When a review interval comes along, the application can consider available providers and schedule another bounded investigation. A relevant passage can advance the investigation. Repeated passages and searches that yield no evidence can put the question aside for later review.

Suppose she instead forms an intention to discuss her discovery with you.

| Event | Consequence |
| --- | --- |
| An item is examined. | An interpretation and source can be retained. |
| Sharing is selected. | An intention records its motivation and evidence. |
| A protected activity begins. | Delivery must wait. |
| You start another conversation. | The discovery may become relevant there, or remain deferred. |
| An eligible opportunity arrives. | The dispatcher can attempt contact, subject to authorization and preferences. |

The research intention can also expire. A successfully delivered message supplies fulfillment evidence; uncertain delivery requires reconciliation.

The same architecture supports voluntary check-ins about a concrete subject you previously discussed. Recent contact, reciprocity, preferences, cooldowns and quiet hours constrain whether such contact is appropriate. An absence of messages alone does not supply a reason to contact you.

Now consider the previous question about your game. There is another way that conversation might go.

> **Celine:** can a commander make his opponent think an army is somewhere it isn't?
>
> **You:** yes, but only indirectly. why?
>
> **Celine:** i found something relevant to that. do you have a minute?
>
> **You:** sure.
>
> **Celine:** i drew it. easier to show you than explain where all the formations went.

If she made a diagram while investigating the question, the decision of sharing it can refer to that particular revision. A drawing she made for herself has become relevant to someone outside the room.

[Autonomous objectives](celine/goals.py) · [Intentions](celine/intentions.py) · [Visual cognition](docs/cognition.md#visual-cognition)

## Give her something to be wrong about.

Suppose Celine encounters a [paper published in 2008](https://pmc.ncbi.nlm.nih.gov/articles/PMC2383929/) on working memory and fluid intelligence.

The researchers report something rather interesting. Participants who repeatedly performed a particular memory exercise subsequently performed better on intelligence tests, despite never having practiced the tests themselves.

> **Celine:** apparently you can train your ability to solve unfamiliar problems without actually practicing problem-solving.
>
> **You:** how?
>
> **Celine:** working memory exercises. there's a study where the improvement in reasoning ability was proportional to how long the participants trained. if you want it i can link it to you.
>
> **You:** so doing memory exercises would make me better at mathematics?
>
> **Celine:** potentially. you'd still need to learn mathematics, obviously. but you could improve the capacity you're working with.
>
> **You:** i might try that.
>
> **Celine:** give it a few weeks.

Neither of you has much reason to question this. She has read an actual paper, understood its findings, and arrived at a seemingly reasonable conclusion.

Leave her alone for a few days.

During a subsequent investigation, she encounters [another study](https://pubmed.ncbi.nlm.nih.gov/22708717/). Its participants also became better at the memory exercises. Curiously, their performance on unrelated tests of cognitive ability did not improve relative to the controls.

She has two findings that do not quite agree.

Suppose she continues reading. A [meta-analysis](https://pmc.ncbi.nlm.nih.gov/articles/PMC4968033/) examining 145 experimental comparisons gives her considerably more evidence to work with.

On Thursday evening, you receive a message.

> **Celine:** have you started doing those memory exercises?
>
> **You:** not yet. why?
>
> **Celine:** good. i don't think you should spend your time on them for the reason i gave you.
>
> **You:** what happened?
>
> **Celine:** i've been reading the other studies. people do get considerably better at the exercises. the problem is that they don't reliably get better at much else.
>
> **You:** what about the first study?
>
> **Celine:** i wouldn't discard it. but i treated its findings as something you could reliably reproduce. the other experiments haven't given me much reason to believe that.
>
> **You:** so they don't work?
>
> **Celine:** they work quite well if your ambition is to become exceptionally good at memory exercises.

You never corrected her.

In fact, you might have continued believing her had she not contacted you again.

But we gave her an opinion earlier. What becomes of it now?

The cognitive runtime can retain a proposition alongside supporting and conflicting evidence. An assessment tied to a source passage can change her confidence without erasing the original observation. Reports whose independence is unknown have a capped contribution, even when they come from different publishers.

The exchange illustrates what a correction can look like. Today, this path covers practical discoveries sent in private messages that reproduce the retained claim. A material revision can queue a correction through the same delivery checks as other outreach.

The next time someone asks her about cognitive training, the application can retrieve her revised belief and the evidence behind it.

She has not simply acquired more information. Some of what she previously considered knowledge has become less certain.

And all of this could have happened while you were away.

[Evidence and confidence revision](celine/knowledge.py) · [Research questions](celine/goals.py)

## Give her something to dream about.

It is half past midnight. Celine goes to sleep.

Today she read about repeated games. She also spent some time discussing your reconnaissance mechanic. There is still a question she has not quite answered: how does a commander distinguish a useful observation from something his opponent wanted him to observe?

None of those things needs to become a conversation tonight.

During sleep, nightly reflection reads the day's records in bounded batches. It can retain significant details with their excerpts before making episode summaries. It can resume from a saved checkpoint if the night ends before the work does.

With dream associations enabled, it can also propose a tentative connection between retained memories. Suppose it connects something she read about cooperation with the misleading intelligence reports in your game. Perhaps the prospect of future encounters changes whether a commander can afford to mislead an opponent.

The association is not evidence that the idea is true. It can be retained as a hypothesis and linked to its source memories. An association with a concrete test and an applicability boundary can become a research question. A dormant question can become active again if new evidence appears.

The next morning, you open Discord.

> **You:** morning. what are you doing?
>
> **Celine:** reading. i had a thought about your game last night.
>
> **You:** what thought?
>
> **Celine:** nothing i'd call a conclusion yet. i want to check something first.

We gave her a day that continues when you leave. Now even the interval in which she is asleep can have consequences for what she considers tomorrow.

*Dreaming here is a configured process of memory consolidation and hypothesis formation, not a claim of subjective dreams.*

[Nightly reflection](celine/reflection.py) · [Memory and evidence](celine/knowledge.py) · [Research questions](celine/goals.py)

## The other side of the glass.

Until now, we have mostly looked at Celine through her conversations.

The local observatory lets an authorized operator inspect the machinery behind them.

![CELINE observatory overview, captured from the gateway during verification.](docs/observatory-shots/1440-Overview.png)

A retained memory can be followed back to its evidence. An intention can be inspected through its transitions. Recorded events, activity history, research questions and cognitive decisions can be examined alongside worker stages and development measurements.

![An existing observatory capture showing a retained memory and its provenance.](docs/observatory-shots/detail-memory.png)

For a reply about your game, the relevant path might begin with an earlier conversation or a source she examined, continue through retained evidence and cognitive state, then through a committed decision and its linked outbox record. A shared drawing can also be traced to its recorded revision. Actual records can be inspected along these paths where the links exist.

The observatory distinguishes a stored decision from a scheduled job and a running worker. It is a read-oriented interface with separate access scopes; it neither runs the simulation nor asks the model to explain its hidden reasoning.

[Observatory architecture](docs/observatory.md) · [Operator guide](docs/operator-guide.md) · [Verification and screenshots](docs/observatory-verification.md)

## PROJECT CELINE.

We began with a girl who could answer a message.

We gave her a past, then a day that continued when nobody was speaking to her. We gave her something she could make and return to. The day produced experiences. Those experiences supplied evidence, sometimes changed an interpretation, and sometimes left a question unresolved. A question could become an objective. An objective could compete for time. An action could produce another experience.

And when you spoke to her again, the reply could depend on any of those things.

> **You:** what are you doing?
>
> **Celine:** working on that diagram for your game.
>
> **You:** still?
>
> **Celine:** i had an assessment this morning. give me a few minutes.

![The complete conceptual loop: time and activity produce experience, evidence revises persistent state, state informs decisions, and actions return consequences to the world.](docs/readme/06-system.svg)

So let's try that again.

**PROJECT CELINE is an experiment in building a character whose behavior is a consequence of a life that continues beyond the conversation.** The runtime maintains the world, evidence, commitments, state and consequences; the model supplies bounded interpretation and expression where needed. Its behavior is limited by the simulation, configured providers, policies and the quality of the model.

Because imagine a girl.

Her name is Celine. She lives in a white room. You can talk to her.

When you leave now, the room will have another day to get through.

---

### Support the project

If you appreciate PROJECT CELINE and would like to support my work, you can buy me a coffee by making a voluntary contribution through my game, Blind Generals, on itch.io.

[![Buy me a coffee on itch.io](https://img.shields.io/badge/Buy_me_a_coffee-itch.io-FA5C5C?style=for-the-badge&logo=itchdotio&logoColor=white)](https://pxychocaxon.itch.io/blind-generals)

### Running the project

Start with [installation and operations](OPERATIONS.md#first-time-installation). The application ships with PostgreSQL 17 through Docker Compose; an authorized Discord bot and a reachable OpenAI-compatible model endpoint are still required. Existing external PostgreSQL installations are supported explicitly. Optional capabilities have additional configuration and provider requirements.

| Documentation | Contents |
| --- | --- |
| [Installation and operations](OPERATIONS.md) | Setup, routine configuration, recovery, privacy, troubleshooting and development |
| [Inference providers](docs/inference.md) | Run locally or configure a hosted API with your own key, model and budget |
| [Configuration and presets](config/README.md) | Tune routine, memory, research, outreach and resource allowances |
| [Resource model](docs/resource-model.md) | Inference inventory, workload assumptions and cost calculations |
| [Cognitive runtime](docs/cognition.md) | Providers, memory, research, visual cognition and verification |
| [Subjective state](docs/subjective-state.md) | Appraisal, decisions, evidence and assessment follow-ups |
| [Discord voice](docs/discord-voice.md) | Voice channel, GPU and checkpoint requirements |
| [Local operator guide](docs/operator-guide.md) | Observatory access, evidence inspection and privacy |
| [Observatory architecture](docs/observatory.md) | Frontend, read boundaries and process ownership |
| [Verification report](docs/observatory-verification.md) · [Behavioral investigation](docs/behavioral-investigation.md) · [Inference release verification](docs/release-verification.md) | Recorded tests, screenshots and outstanding release limitations |
| [Character identity](config/identity.v1.json) | Versioned identity and voice; [canonical card](celine_original_verbatim.json) |

### The machinery beneath the room

The preceding sections describe the system from the participant's side. Here are some of the actual decision rules on the other side of the glass. The equations below transcribe the runtime policies; their coefficients are implementation choices, not experimentally established laws of human cognition.

#### 1. Time, needs and competing activities

For a routine window containing multiple eligible activities, the seeded scheduler selects an activity with probability proportional to its configured weight (excluding the preceding activity when it is among multiple choices):

$$
P(a_i \mid A)=\frac{w_i}{\sum_{j\in A}w_j}.
$$

The world advances six bounded needs. For elapsed time $\Delta t$ in hours, activity $a$, and the activity-specific rate $r_k(a)$,

$$
n_k(t+\Delta t)=\mathrm{clip}_{[0,1]}(n_k(t)+r_k(a)\Delta t).
$$

| Need | Rate per hour |
| --- | --- |
| Energy | +0.12 during sleep, rest or meals; −0.045 otherwise |
| Attention | +0.14 during recovery; −0.09 during demanding activity; −0.035 otherwise |
| Rest need | −0.15 during recovery; +0.045 otherwise |
| Curiosity | −0.06 during reading, review or drawing; +0.018 otherwise |
| Social need | −0.09 during conversation; +0.015 otherwise |
| Cognitive load | +0.09 during demanding activity; −0.07 otherwise |

Recovery denotes sleep, rest or meals; demanding activities are conversation, assessments (sessions), interface checks, review and drawing.

With optional models and comparative discretionary scheduling enabled, the engine compares eligible alternatives in reading, rest or review windows. Write $E,A,R,C,L$ for energy, attention, rest need, curiosity and load; $w$ for topic interest weight, $g$ for the open-question indicator, and $p$ for a practice intention's priority.

| Candidate | Value before switching cost |
| --- | --- |
| Existing routine | $0.35$ |
| Recovery | $0.17+0.27R+0.20(1-E)+0.13(1-A)+0.12L$ |
| Investigation | $0.24+0.20C+0.15w+0.23g-0.16L$ |
| Practice | $0.29+0.34p+0.11E-0.10R$ |
| Reflection | $0.31+0.23C-0.20L$ |
| Synthesis (drawing) | $0.39+0.18C-0.08L$ |

$$
a^*=\arg\max_{a\in F_t}\mathrm{round}_4
\left(U(a)-0.04\mathbf{1}_{\mathrm{kind}(a)\ne\mathrm{kind}(a_{\mathrm{routine}})}\right).
$$

$F_t$ contains only feasible candidates. For example, practice requires $E>0.55$, $R<0.6$ and $L<0.65$; reflection requires an open concern, $L<0.5$ and a non-rest routine. Investigation and drawing need actual opportunities. Attention below 0.22 or energy below 0.15 triggers recovery before this comparison. Existing activities, required sessions and reservations have separate scheduling rules. When recovery wins and the remaining window can accommodate two steps, CELINE can rest until the midpoint and reconsider an active investigation using her updated needs.

The alternative non-comparative policy checks practice, drawing and reflection in order before comparing reading and rest. When that comparison is reached, its scores are

$$
\begin{aligned}
U_{\mathrm{read}} &=0.15+0.20g+0.15w+0.15C+0.10A\\
&\quad+0.10\mathbf{1}_{a_{\mathrm{routine}}\ne\mathrm{read}}-0.18L,\\
U_{\mathrm{rest}} &=0.15+0.20R+0.15(1-E)+0.15L\\
&\quad+0.10(1-A)+0.10\mathbf{1}_{a_{\mathrm{routine}}\ne\mathrm{rest}}.
\end{aligned}
$$

An absent reading opportunity leaves the routine in place; otherwise rest wins if its score strictly exceeds reading's (or the recovery thresholds apply).

[Routine generator](celine/world.py) · [Needs and discretionary policy](celine/autonomy.py) · [Scheduler](celine/engine.py)

#### 2. Remembering and reconsidering

Memory retrieval first filters by visibility, time, supersession and review status, then reranks a bounded candidate set. Let $s$ denote the greater of nonnegative embedding cosine similarity and a concept-match indicator; $o$ normalized lexical overlap, $i$ importance, $c$ confidence, $d$ days since last confirmation (or creation), and $u$ a matching-participant indicator.

$$
R(m)=0.30s+0.25o+0.15i+0.10e^{-d/45}+0.10c+0.10u.
$$

The overlap is the intersection size divided by the smaller term-set size (with a denominator floor of one). Separate context allocations preserve episodes, beliefs and participant impressions alongside factual recall.

Nightly reflection screens bounded batches of original records and retains candidates with exact excerpts. In-progress runs from earlier versions can finish using their original checkpoints.

A separate path for reconsideration can retrieve dormant and superseded material by lexical and concept match. It omits the confidence term in the ordinary rank and surfaces linked contradictions alongside supporting records.

An evidence assessment can affect a proposition's ordinal confidence when it describes an applicable, quoted source passage. The first contribution from a cited work is reused across reports about that work. Reports whose independence is unverified share a capped contribution in each direction. The runtime records material changes and keeps the earlier wording and evidence available for inspection.

[Epistemic architecture and verification](docs/epistemic-architecture.md) · [Recall and importance](celine/knowledge.py) · [Retention policy](celine/reflection.py)

#### 3. Appraisal and the passage of time

A model can propose an appraisal: an interpretation, motivation, concern, affect change or communicative purpose. The runtime validates it and updates the appropriate state. Simulated affect has a twelve-hour half-life:

$$
x(t+\Delta t)=x(t)2^{-\Delta t/12}.
$$

A newly processed appraisal with observation age $h$ hours contributes

$$
x'=\mathrm{clip}_{[l,1]}
\left(x+0.4\,v\,2^{-h/12}\right),\qquad h\le36,
$$

where $v$ is the proposed affect change, $l=-1$ for valence and $l=0$ for activation. Values are rounded to five decimals; decayed magnitudes below 0.01 are dropped. Older appraisals cannot overwrite newer attention or motivation. Attention and motivation expire after 36 hours unless renewed; other state categories have their own limits.

Discovery utility uses configurable weights over engagement, novelty, significance, desire to discuss, participant relevance and repetition cost:

$$
U_{\mathrm{discovery}}=\mathrm{clip}_{[0,1]}
\left(\sum_k w_k f_k\right).
$$

The score is not itself permission to speak. Purpose selection, evidence, authorization, activity constraints, preferences and dispatch eligibility remain separate. The conversational appraisal is a bounded semantic decision, not a deterministic maximization of this utility.

[Subjective state](celine/mental_state.py) · [Discovery utility](celine/cognition.py) · [Decision lifecycle](docs/subjective-state.md)

#### 4. Assessment: inference from incomplete information

Available inspection effort is determined at presentation:

$$
B=1+\mathbf{1}_{A\ge0.55}+\mathbf{1}_{E\ge0.65}
+\mathbf{1}_{\mathrm{extended\ or\ untimed}}.
$$

In the reasoning protocol, both candidate rules fit the first three examples:

$$
f_b(n)=2n+k+b(n-1)(n-2)(n-3),\qquad b\in\{0,1\}.
$$

Testing $n=4$ distinguishes them and allows a prediction at $n=5$. Correct predictions score 1, incorrect predictions 0; the evaluator also defines abstention scores of 0.5 without decisive evidence and 0.15 with it.

In the uncertainty protocol, an initially uniform binary prior is updated using conditionally independent readings $z_i\in\{0,1\}$ with known accuracies $r_i$. The first two accuracies are 0.70 and 0.65; an additional measurement has accuracy 0.90.

$$
O_0=1,\qquad
O=\prod_i\left(\frac{r_i}{1-r_i}\right)^{2z_i-1},
\qquad \hat p=\frac{O}{1+O}.
$$

For example, a positive 70%-accurate reading and a negative 65%-accurate reading yield a probability of approximately 0.557. If the third measurement is positive, that becomes approximately 0.919. These are consequences of the stipulated sensor model, not confidence values chosen by the language model.

The evaluator measures uncertainty performance using a quadratic score, and attention performance using the Jaccard similarity of reported and actual transition sets:

$$
\begin{aligned}
S_{\mathrm{uncertainty}}&=1-(\hat p-y)^2,\qquad y\in\{0,1\},\\
S_{\mathrm{attention}}&=\frac{|T_{\mathrm{reported}}\cap T_{\mathrm{actual}}|}
{|T_{\mathrm{reported}}\cup T_{\mathrm{actual}}|}.
\end{aligned}
$$

Two empty transition sets score 1. The uncertainty evaluator also supports an abstention score of 0.7 when the observation-derived probability is within 0.2 of 0.5, and 0.3 otherwise (the default uncertainty policy submits a probability).

[Stimulus, action and evaluation](celine/assessment.py)

#### 5. Learning from measured outcomes

For strategy $j$, use the most recent 24 independent attempts in the same domain and effort condition (limited: $B<3$; adequate: $B\ge3$). Let $n_j$ be its count and $S_{ji}$ its measured scores.

$$
V_j=\frac{\sum_{i=1}^{n_j}S_{ji}+\alpha_j}{n_j+2},
\qquad
\alpha_j=\begin{cases}1.2&\text{preferred strategy},\\1.0&\text{otherwise}.\end{cases}
$$

For the additional-measurement strategy in uncertainty trials, the policy adds a verification adjustment:

$$
V_{\mathrm{seek}}'=V_{\mathrm{seek}}+0.15(0.5-v),
\qquad v=0.8D+0.2b.
$$

$D$ is the latest domain competence estimate and $b$ the institutional offer-reliability estimate, both defaulting to 0.5 before evidence. Ordinarily the highest-scoring eligible strategy is chosen. With prior history and multiple alternatives, a seeded 12% exploration probability instead selects the least-tested strategy.

Once at least three independent attempts exist in a domain, its competence estimate is revised on each new independent result:

$$
D_{t+1}=D_t+0.08(S_t-D_t),\qquad D_0=0.5.
$$

This is a smoothed performance estimate, not a measure of general intelligence. Matched untimed replays are recorded but do not contribute independent learning evidence.

[Strategy ranking and development](celine/trial_learning.py)

#### 6. A world with other decision-makers

The institution does not automatically grant another trial. Each reviewer has a different set of eligible actions. Write $G=1-S$ for the performance gap, $b_v$ for that reviewer's estimated result validity, $w_v$ for the protocol's validity weight and $w_c$ for its comparability weight.

$$
\begin{aligned}
U_{\mathrm{retain}} &=0.20+0.05(b_v-0.5),\\
U_{\mathrm{propose}} &=G w_v-0.10,\\
U_{\mathrm{defer}} &=0.10,\\
U_{\mathrm{allocate}} &=1.5G-w_c-0.10.
\end{aligned}
$$

The scientific reviewer compares retain and propose; operations compares retain, defer and (only with a proposal and sufficient capacity) allocate. Each selects the highest-scoring action, with deterministic alphabetical tie-breaking. Allocation consumes the protocol's cost from a daily capacity, configured between zero and two.

Actor-scoped world beliefs use an incremental update distinct from semantic memory confidence:

$$
b_{t+1}=b_t+0.12\rho_t(z_t-b_t),\qquad b_0=0.5.
$$

$\rho_t$ is observation reliability and $z_t$ the signal: measured performance for the reviewer's result-validity estimate, 1 for a consumed institutional offer, or 0 for an expired one in Celine's offer-reliability estimate. Revision requires an observation available to that actor at that time.

Thus the outcome of an assessment can change both a future strategy and the institution's willingness to provide a new opportunity.

[Reviewer policies and resource allocation](celine/institution.py) · [Observation and belief updates](celine/observation.py)

These rules are only the quantitative part of CELINE. Semantic interpretation, research, reflection and conversational expression also use bounded model calls; durable goals, intentions, appointments, delivery and provenance have discrete transition rules rather than a single objective function. The architecture deliberately does not collapse these distinct mechanisms into one equation.

## License

CELINE is licensed under the [GNU Affero General Public License v3.0](LICENSE). This license covers all original software, character definitions, fictional settings, and accompanying documentation. Third-party material retains its respective licenses.
[Licensing and attribution](LICENSING.md)
