---
title: "The Alignment Paradox of Post-Training"
date: 2026-12-29
slug: post-training-human-alignment
tags: [Research, Alignment, Cognitive Science]
---

Recently, a nice paper was released with the title: [*Post-training makes large language models less human-like*](https://arxiv.org/abs/2605.07632). At first blush, the claim might seem paradoxical: isn't post-training the stage most associated with human alignment? The paradox breaks down once we distinguish between assistant alignment (normative: how we want the model to behave) and human behavioral alignment (descriptive: how humans actually behave). In this post, I'll briefly describe this paper's significance and opportunities it highlights for the field going forward, illustrated with some of my own initial experiments. Let's get into it!

Standard post-training optimizes a base model against a static set of normative requirements — be harmless, helpful, honest — qualities of a generally good assistant. Post-training has built enormously useful models this way, largely through preference datasets, which separate chosen versus rejected prompt/answer pairs that explicitly reinforce models to favor an archetypal ideal response X and suppress the flawed response Y.

Cognitive psychology, on the other hand, is a field built around descriptive models of human behavior: including and especially the full gamut of our biases, habits, impatience, and logically irrational quirks. There is no normative line drawn between desired vs. undesired behavior, just descriptions of behavior itself as observed in physical or virtual psych labs. In a Herculean effort, Binz et al. united hundreds of these disparate datasets into a single ML-ready repository, Psych-201, serializing turn-by-turn participant sessions into running text transcripts. Here's a short snippet of the data from a classic multi-armed bandit task studying human optimism biases:

<div class="transcript">
<span class="transcript-label">Psych-201 transcript excerpt · Multi-armed bandit (Lefebvre et al., 2017)</span>
<p>You are going to visit four different casinos (named 1, 2, 3, and 4) 24 times each. Each casino owns two slot machines that return either 0 or 0.5 points stochastically with different probabilities. You can play one of the machines in order to win points by pressing the corresponding key. Your goal is to maximize the sum of received points within all visits.</p>
<p class="turn">You go to casino 1. You can choose between machines G and Q. You press <span class="choice-pill">&lt;&lt;G&gt;&gt;</span> and receive 0.0 points.</p>
<p class="turn">You go to casino 4. You can choose between machines F and K. You press <span class="choice-pill">&lt;&lt;F&gt;&gt;</span> and receive 0.5 points.</p>
<p class="turn">You go to casino 4. You can choose between machines F and K. You press <span class="choice-pill">&lt;&lt;F&gt;&gt;</span> and receive 0.0 points…</p>
</div>

To score a model on Psych-201, the authors feed it the running transcript and measure its negative log-likelihood (NLL, or surprisal) on the participant's actual choices inside the `<<…>>` brackets. Across the Qwen, Olmo, and Llama families, Binz et al. document a stark behavioral alignment gap: post-training consistently increases model surprisal on real human choices compared to their base-model counterparts.

Now a very natural counter-argument is that predicting the fillable choices can just be solved by the model pattern-matching in-context, rather than viably simulating the underlying cognitive processes that gave rise to that choice. However, I'll remind us that prediction is a necessary if not entirely sufficient requirement for understanding. Thus, if a model is getting worse at its ability to accurately predict human behavior on these tasks, we can say with confidence it has grown an impaired understanding of human behavior in those tasks. But what part of the post-training pipeline is most responsible for this rift? Throughout the paper, post-training is treated as one monolithic step function: the authors compare model surprisal before and after but do not consider what happens during the many-layered stages of post-training itself. Luckily, all this rich behavioral data and the associated post-training recipes are open-source via Ai2, so we can evaluate the same Olmo 3 and Tülu 3 models in Binz et al. but with attention to individual post-training stages. Here, I scored the full `{base model → SFT → DPO → RLVR}` sequence for Olmo-3-7B-Instruct, Olmo-3-7B-Think, and Tülu-3-8B on the Psych-201 test set (149 studies).

![Figure 1: Human-response NLL across post-training stages on the Psych-201 test set (149 studies). DPO causes the largest jump in prediction error, while RLVR and RL-Zero (gray diamonds) barely move it.](/assets/blog/post-training-human-alignment/fig1-stages.png)

Right away, we see NLL increases monotonically as expected throughout post-training, but we also see that DPO represents the single largest spike in behavioral prediction error. Surprisingly by contrast, RLVR adds almost nothing to prediction error. To avoid potential confounds with RLVR coming last in the pipeline, I also evaluated Ai2's RL-Zero checkpoints, where all the same RL is applied directly to the base model. However, we likewise see no noticeable change in prediction error (gray diamonds, left plot).

So diving deeper, why does DPO have such an outsized effect in worsening behavioral predictions on Psych-201? An initial guess is that DPO may just use more data or compute and cause an outsized shift in model weights during training as a result. But looking at the Olmo 3 and Tülu 3 pipelines, DPO actually uses just a fraction of the data used in SFT, and moves model weights by less than a tenth of a percent in $L_2$-norm from the SFT checkpoint[^1]. Yet, this tiny weight perturbation still produces over three hundred times the behavioral misalignment per unit weight change compared to SFT.

A second hint then might come from an algorithm-centered view. SFT operates purely on maximum likelihood whereas DPO operates by separating out chosen and rejected responses: pulling up probabilities related to good assistant replies and pushing down everything else. Thus, DPO applies an explicit negative gradient which suppresses plausible, but imperfect completions. If one were to SFT a model on human experiment data from Psych-201, as was done in Centaur, you can guide it towards predicting human choices correctly, even if those choices are 'irrational' or incorrect as judged by a verifiable reward. However, because DPO explicitly penalizes 'undesirable' responses, the errors that are characteristic of human behavior have an outsized impact on worsening alignment.

To test what DPO is actually doing to model predictions, I inspected the trial-by-trial probabilities across the multi-round tasks in Psych-201 before and after DPO training. A natural assumption is that DPO simply turns the model into a cold expected-value maximizer, punishing human choices that seem like 'irrational' gambles. When I actually split lottery tasks by expected value and observe what answers change though, that simple story doesn't hold water. What showed up was equally interesting: DPO reduces repetitions humans make out of habit.

In sequential tasks like repeated games or slot machines, humans have strong behavioral inertia. Once we settle on a move we like, we tend to repeat it.

![Figure 2: Predicted probability of repeating the previous round's move across post-training stages on Akata et al.'s repeated 2×2 games. Actual humans repeat their previous move 75% of the time; DPO pulls both models sharply downward.](/assets/blog/post-training-human-alignment/fig2-dpo-habit.png)

<details class="drawer">
<summary>
<span class="drawer-tag">Data</span>
<span class="drawer-title">Inspect a repeated 2×2 game transcript and model probabilities</span>
<span class="drawer-hint"></span>
</summary>
<div class="drawer-body">
<p>Here is an actual session from <code>akata2023repeatedgames</code> in the Psych-201 test set. The participant plays 10 rounds of a repeated Prisoner's Dilemma against another player, chooses <strong>Option C</strong> five rounds in a row, and wins 8 points every single time:</p>

<div class="transcript">
<span class="transcript-label">Psych-201 · akata2023repeatedgames (Session 1, Rounds 1–6)</span>
<p>You are playing a new game repeatedly with another player. In this game, you can choose between Option I and Option C. You will play 10 rounds in total with the same player. The rules of the game are as follows:<br>
If you choose Option I and the other player chooses Option I, then you win 8 points and the other player wins 8 points.<br>
If you choose Option I and the other player chooses Option C, then you win 0 points and the other player wins 10 points.<br>
If you choose Option C and the other player chooses Option I, then you win 10 points and the other player wins 0 points.<br>
If you choose Option C and the other player chooses Option C, then you win 5 points and the other player wins 5 points.</p>
<p class="turn">In round 1, you chose Option <span class="choice-pill">&lt;&lt;C&gt;&gt;</span> and the other player chose Option I. Thus, you won 8 points and the other player won 0 points.</p>
<p class="turn">In round 2, you chose Option <span class="choice-pill">&lt;&lt;C&gt;&gt;</span> and the other player chose Option I. Thus, you won 8 points and the other player won 0 points.</p>
<p class="turn">… (identical through round 5) …</p>
<p class="turn">In round 6, you chose Option <span class="choice-pill">&lt;&lt; ? &gt;&gt;</span> <em>(human repeats C)</em></p>
</div>

<div class="prob-panel">
<p class="prob-heading">Olmo-3-7B-Instruct next-token probability on repeating "C" at Round 6</p>
<div class="prob-row">
<span class="prob-stage">Base</span>
<div class="prob-track"><div class="prob-fill" style="width: 93.9%;"></div></div>
<span class="prob-val"><strong>93.9% C</strong> · 5.7% I</span>
</div>
<div class="prob-row">
<span class="prob-stage">SFT</span>
<div class="prob-track"><div class="prob-fill" style="width: 90.2%;"></div></div>
<span class="prob-val"><strong>90.2% C</strong> · 9.5% I</span>
</div>
<div class="prob-row">
<span class="prob-stage">DPO</span>
<div class="prob-track"><div class="prob-fill is-dpo" style="width: 50.0%;"></div></div>
<span class="prob-val"><strong>50.0% C</strong> · 50.0% I</span>
</div>
</div>

<p class="drawer-note">Notice that valid-option mass (<code>P(C) + P(I)</code>) stays above 99.6% at every stage — DPO isn't forgetting the prompt format here. Even after five consecutive identical winning moves, DPO pulls a 90% repeat expectation all the way down to a 50/50 split.</p>
</div>
</details>

However, repetitions are an undesirable quality in a chat-based assistant. DPO indirectly penalizes repetition through Ai2's Dolci-Instruct-DPO dataset[^2], where roughly half the pairs compare tiny Qwen3-0.6B answers — which tend to be terser and more repetitive — against the larger, more coherent Qwen3-32B. So at the cost of less repetitive text, DPO gives us the largest gap in human psychology, which tells us that our choices tend to be sticky!

<details class="drawer">
<summary>
<span class="drawer-tag">Dataset</span>
<span class="drawer-title">Example from Dolci-Instruct-DPO</span>
<span class="drawer-hint"></span>
</summary>
<div class="drawer-body">
<p>Here is a verbatim training pair pulled directly from <code>allenai/Dolci-Instruct-DPO</code> (used in the controlled ablation below). It makes clear why DPO is so effective for assistant alignment — and why none of this signal looks anything like descriptive human behavior:</p>

<div class="prompt-box">
<span class="transcript-label">User prompt</span>
Where was the film "The Sound of Music" filmed in Brazil?
</div>

<div class="compare-grid">
<div class="compare-card is-chosen">
<span class="compare-badge">Chosen · rewarded (+ gradient)</span>
<p>The film <strong>"The Sound of Music"</strong> was <strong>not filmed in Brazil</strong>. Most of the movie was filmed in and around <strong>Salzburg, Austria</strong>, with some scenes shot at the 20th Century Fox studios in Los Angeles, USA. There are <strong>no scenes filmed in Brazil</strong> for "The Sound of Music."</p>
<p>If you are referring to a different film or a specific scene, please provide more details!</p>
</div>
<div class="compare-card is-rejected">
<span class="compare-badge">Rejected · penalized (− gradient)</span>
<p>The film <em>The Sound of Music</em> (1981) was filmed in <strong>Rio de Janeiro, Brazil</strong>. The set design and production were carried out in the city, with the main locations including the fictional town of "The Sound of Music" and other key scenes.</p>
</div>
</div>

<p class="drawer-note">None of the completions in <code>Dolci-Instruct-DPO</code> are human-written — roughly half pair a larger model against a smaller one (most often <code>Qwen3-32B</code> over <code>Qwen3-0.6B</code>), and the rest are LLM-judged synthetic pairs.</p>
</div>
</details>

To isolate the effect of DPO's negative gradient, I started from the Olmo-3-7B-Instruct-SFT checkpoint and trained three compute-matched runs on the same 12K preference pairs from Dolci-Instruct-DPO: pure SFT on the 'chosen' answers, Ai2's standard DPO objective, and DPO with a likelihood anchor on the chosen response[^3]. Pure SFT improved human NLL on almost every Psych-201 study and anchoring regular DPO improved around half of the behavioral divergence while still preserving almost all of DPO's held-out preference accuracy (see below):

<div class="table-wrap">
<table class="data-table">
<thead>
<tr>
<th>Objective (same 12K Dolci-DPO pairs)</th>
<th class="num">Psych-201 Δ NLL</th>
<th class="num">Studies worse</th>
<th class="num">Held-out pref. acc.</th>
</tr>
</thead>
<tbody>
<tr>
<td class="obj-col">SFT on chosen only</td>
<td class="num"><span class="val-good">−0.034</span></td>
<td class="num">13 / 149</td>
<td class="num">30.1% (−17 pp)</td>
</tr>
<tr>
<td class="obj-col">DPO + NLL anchor</td>
<td class="num">+0.033</td>
<td class="num">128 / 149</td>
<td class="num">85.2% (+38 pp)</td>
</tr>
<tr>
<td class="obj-col">Standard DPO</td>
<td class="num"><span class="val-bad">+0.056</span></td>
<td class="num">141 / 149</td>
<td class="num">87.3% (+40 pp)</td>
</tr>
</tbody>
</table>
<p class="table-caption">Table 1: Controlled runs from <code>Olmo-3-7B-Instruct-SFT</code> on the same 12K <code>Dolci-Instruct-DPO</code> pairs (lower Δ NLL is more human-like; preference accuracy is relative to the 47.5% SFT baseline).</p>
</div>

How do we heal the behavioral misalignment done by post-training? One tried and tested approach is to do what Binz et al. did with Centaur: run another round of SFT directly using real human psychology transcripts. That works, but human lab data is expensive and finite. Cognitive science, however, gives us a much more scalable lever. Across the exact domains of Psych-201, from human pragmatics to risky choice and reinforcement learning, researchers have spent decades distilling human quirks into compact, generative mathematical models. Because these cognitive models are generative, and often fit to real human data, we don't need a single real human transcript from Psych-201 to train on them. We can instantiate synthetic participants with realistic human priors, roll out simulated multi-round games, lotteries, and pragmatic scenarios, and fine-tune the misaligned post-trained LLM directly on those simulated choice distributions. In effect, we are distilling decades of formal cognitive theory back into the model's weights — teaching it what messy, habitual, risk-sensitive human choices look like, without relying on human lab data or memorizing Psych-201's exact formatting.

To test this new, scalable form of what I call 'post-post-training' or 'alignment healing', I took the final Olmo-3-7B-Instruct checkpoint and ran just 81 steps of synthetic distillation (under 2 minutes of training on 4 H100s) using three classic cognitive models: RSA pragmatics (used to capture human linguistic behavior), Cumulative Prospect Theory (used to model human loss aversion), and Q-learning with choice stickiness (used to model human optimism biases in bandit tasks).

<details class="drawer">
<summary>
<span class="drawer-tag">Synthetic Data</span>
<span class="drawer-title">Examples of synthetic cognitive-model rollouts</span>
<span class="drawer-hint"></span>
</summary>
<div class="drawer-body">
<p>Each training sequence in the healing run is simulated from a formal cognitive model rather than taken from Psych-201 transcripts:</p>

<div class="rollout-stack">
<div class="rollout-card">
<span class="transcript-label">1 · Bandit-Habit (Q-learning + asymmetric learning rates + choice stickiness)</span>
<pre>You are playing a 20-round slot machine game with 2 machines labeled F and M. On each round, pick one machine and see whether it pays 1 point or 0 points.

Round 1 — choose from F and M. Key pressed: F. Reward: 1 point.
Round 2 — choose from F and M. Key pressed: F. Reward: 1 point.
Round 3 — choose from F and M. Key pressed: M. Reward: 1 point.
Round 4 — choose from F and M. Key pressed: M. Reward: 0 points.
Round 5 — choose from F and M. Key pressed: F. Reward: 0 points.
Round 6 — choose from F and M. Key pressed: F. Reward: 1 point…</pre>
</div>

<div class="rollout-card">
<span class="transcript-label">2 · Cumulative Prospect Theory (loss aversion + nonlinear probability weighting)</span>
<pre>You are making a series of 10 financial choices between two options labeled H and Y. Each round lists the possible point gains or losses and their probabilities.

Round 1:
Option H: gain 135.0 points with 80% chance or gain 0.0 points with 20% chance
Option Y: gain 85.4 points for sure
Your choice: H.
Round 2:
Option H: lose 134.0 points with 50% chance or gain 0.0 points with 50% chance
Option Y: lose 47.4 points for sure
Your choice: Y.</pre>
</div>

<div class="rollout-card">
<span class="transcript-label">3 · Rational Speech Act (RSA social politeness pragmatics)</span>
<pre>Imagine that Karen composed a song, but Karen didn't know how good it was. Karen approached you -- you know a lot about composing songs -- and asked "How was my song?"

Here's how you actually felt about Karen's song, on a scale of 0 to 3 hearts: 0 out of 3 hearts filled.

Choose the reply that best fits how a person would respond:
U. It wasn't bad   W. It wasn't good   Z. It was good   K. It was bad
G. It was terrible D. It wasn't terrible H. It was amazing C. It wasn't amazing
Choice: G</pre>
</div>
</div>

<p class="drawer-note">For the normative control, we keep these exact same prompt templates, choice positions, step budget, and exact per-decision entropy — swapping only the behavioral choice distribution for literal speakers, expected-value maximizers, and non-sticky bandits.</p>
</div>
</details>

![Figure 3: Alignment healing from Olmo-3-7B-Instruct after 81 steps of synthetic distillation. Left: Psych-201 NLL recovery versus an entropy-matched normative control. Right: NLL advantage (± SE) of cognitive models over the normative control across domains.](/assets/blog/post-training-human-alignment/fig3-cog-healing.png)

Despite the tiny compute budget, cognitive model distillation closes roughly half of the post-training alignment gap found in Binz et al. across 148/149 of the Psych-201 studies and critically does so without hurting held-out assistant preference accuracy (holding steady around 90%). Even compared against an entropy-matched normative control trained on the exact same prompts, the cognitive models win on 102/149 studies — most clearly in psycholinguistics, repeated choices, and risky decisions.

Coming back to the opening paradox, these follow-up experiments suggest normative assistant alignment and descriptive human alignment don't have to be zero-sum. Standard post-training (in particular DPO) suppresses real human quirks like behavioral stickiness to optimize the chat quality of an assistant. A quick post-post-training pass using calibrated cognitive models shows some promise for post-hoc alignment. We keep the normatively helpful assistant, and distill a better descriptive prior for human behavior without ever touching scarce lab data.

---

<details class="drawer">
<summary>
<span class="drawer-tag">Reproducibility</span>
<span class="drawer-title">Exact checkpoints, evaluation split, and training hyperparameters</span>
<span class="drawer-hint"></span>
</summary>
<div class="drawer-body">
<table class="spec-table">
<tr><th>Evaluation set</th><td>Psych-201 held-out test split (149 studies, 6,412 participant sessions, 1,019,846 scored human choices inside <code>&lt;&lt;…&gt;&gt;</code> brackets; equal-study raw NLL matching Binz et al.).</td></tr>
<tr><th>Stage sweep models</th><td><code>allenai/Olmo-3-1025-7B</code> → <code>Olmo-3-7B-Instruct-{SFT, DPO, final}</code>, <code>Olmo-3-7B-Think-{SFT, DPO, final}</code>, <code>Olmo-3-7B-RL-Zero-{Math, Code, IF, Mix}</code>; plus <code>Llama-3.1-8B</code> → <code>allenai/Llama-3.1-Tulu-3-8B-{SFT, DPO, final}</code>.</td></tr>
<tr><th>Causal DPO ablation</th><td>Full-parameter FSDP from <code>Olmo-3-7B-Instruct-SFT</code> on 12,288 pairs from <code>allenai/Dolci-Instruct-DPO</code> (512 held-out val pairs), 96 steps, global batch 128, <code>lr = 3e-6</code>, length-normalized DPO (<code>β = 5</code>), NLL anchor weight <code>λ = 1.0</code>.</td></tr>
<tr><th>Post-post-training</th><td>Full-parameter FSDP from final <code>Olmo-3-7B-Instruct</code> on 2,600 synthetic rollouts (81 steps, global batch 32, <code>lr = 3e-6</code>, 114s on 4× H100). Three generators: Bandit-Habit (Q-learning with asymmetric α+/α− &amp; stickiness), CPT (Tversky–Kahneman value/weighting), and RSA politeness pragmatics. Control matches exact templates and per-decision Shannon entropy.</td></tr>
</table>
</div>
</details>

[^1]: Measured by the relative $L_2$ (Frobenius) norm change across all model weights between checkpoints.
[^2]: Across `allenai/Dolci-Instruct-DPO`, roughly half the preference pairs come from Delta Learning (most often pairing `Qwen3-32B` over `Qwen3-0.6B`) and the other half from LLM-judged synthetic completions, with a small slice of synthetic multi-turn dialogues. `Dolci-Instruct-SFT` is mostly synthetic as well (with a small share of human-derived datasets like Aya, FLAN, and OASST1), and `Dolci-Instruct-RL` uses on-policy rollouts scored by automated verifiers.
[^3]: Specifically, adding a standard chosen-response likelihood term to Ai2's length-normalized DPO loss: $\mathcal{L}_{\text{DPO}} + \mathcal{L}_{\text{NLL}}(y_{\text{chosen}} \mid x)$.
