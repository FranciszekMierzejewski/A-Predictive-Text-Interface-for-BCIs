# A Predictive-Text Interface for Brain-Computer Interfaces

## Project Overview

This project investigates the development of a predictive-text interface for a non-invasive, EEG-based Brain-Computer Interface (BCI) speller.

Conventional P300 spellers require users to select individual characters through repeated visual stimulus intensifications. This creates a substantial communication bottleneck, as each character can require multiple stimulus repetitions to achieve sufficient classification confidence.

The aim of this project is to improve communication efficiency by integrating a **Modified Kneser–Ney (MKN) trigram language model**, EEG-based target classification, cost-aware word prediction and adaptive stimulus presentation.

The proposed system will use linguistic context to predict likely words and letters, combine these predictions with EEG classification evidence, and adapt the interface according to the confidence of its predictions.

The overall objective is to reduce the number of selections and the time required to communicate, while maintaining reliable target classification and minimising the cost of incorrect predictions.

## Research Objectives

The project investigates three principal contributions:

1. **Confidence-Gated Interface Assertiveness:** Dynamically adjusts the visibility and prominence of word predictions according to prediction confidence.
2. **Error-Aware Prediction Selection:** Selects word suggestions by minimising expected communication and correction costs rather than simply choosing the most probable word.
3. **Entropy-Driven Adaptive Flashing:** Uses language-model probabilities to prioritise relevant stimuli and reduce unnecessary intensifications while preserving the statistical properties required for reliable P300 detection.

These contributions will be integrated into a predictive BCI speller and evaluated against conventional and existing predictive-speller approaches.

---

## Dataset

### A Crowdsourced Corpus of AAC-like Communications

The language model will be trained using *A Crowdsourced Corpus of AAC-like Communications*, developed by Keith Vertanen and Per Ola Kristensson (2011).

Dataset: https://aactext.org/imagine/

The corpus contains approximately 6,000 fictional AAC-like communications created through Amazon Mechanical Turk. Participants were asked to invent messages as though they were communicating using a scanning-style AAC interface.

The dataset was designed to represent conversational AAC language more closely than conventional text sources such as newswire articles or telephone conversations.

Its domain includes:
- Everyday conversational communication.
- Questions and answers.
- Requests and instructions.
- Social interactions and relationships.
- Expressions of emotion.
- Personal and physical needs.
- Informal conversational language.

The corpus is relevant to this project because its messages are generally short, practical and conversational, reflecting the type of communication that a predictive AAC interface should support.

**Dataset limitation:** The messages were created by crowdsourced workers imagining AAC communication. They are not direct recordings of communications produced by AAC users. This limitation will be acknowledged when interpreting the language model's performance.

### Dataset Splits

| File | Communications | Purpose |
|---|---:|---|
| `sent_train_aac.txt` | 5,000 | Training the language model |
| `sent_dev_aac.txt` | 551 | Development and parameter tuning |
| `sent_test_aac.txt` | 563 | Final evaluation |

The training set will be used to construct the n-gram statistics. The development set will be used to compare model configurations, while the test set will be reserved for final evaluation.

### Licence and Attribution

The communication corpus is distributed under the Creative Commons Attribution 4.0 International (CC BY 4.0) licence.

This permits the dataset to be used and adapted, provided appropriate attribution is given.

Citation:

Vertanen, K. and Kristensson, P. O. (2011). *The Imagination of Crowds: Conversational AAC Language Modeling using Crowdsourcing and Large Data Sources*. Proceedings of EMNLP 2011, pp. 700–711.

Dataset: https://aactext.org/imagine/

Licence: https://creativecommons.org/licenses/by/4.0/

The files `lm_test_switch.txt` and `lm_test_comm.txt` are explicitly excluded from the corpus licence and will not be used.

---

## System Architecture

The proposed system consists of five interconnected components.

### 1. Modified Kneser–Ney Trigram Language Model

A statistical trigram language model will predict the probability of the next word based on the preceding two words:

\[
P(w_i \mid w_{i-2},w_{i-1})
\]

The model will be trained using the AAC communication corpus.

Modified Kneser–Ney smoothing will be used to address sparse and unseen n-gram sequences through:

- Discounting observed n-gram counts.
- Estimating continuation probabilities from distinct preceding contexts.
- Interpolating trigram, bigram and unigram probability distributions.

The model will produce a probability distribution over possible next words.

Where the user has partially entered a word, the model will also provide prefix-conditioned next-character probabilities. These probabilities can inform both the displayed predictions and the prioritisation of letter stimuli.

Special tokens will represent sentence boundaries and unknown vocabulary:

- `<s>`: Beginning of sentence.
- `</s>`: End of sentence.
- `<unk>`: Unknown word.

### 2. EEG Classification and Linguistic Priors

The BCI will use P300 responses elicited by visual stimulus intensifications to identify the user's intended target.

The EEG decoder will estimate the likelihood that each flashed target corresponds to the user's intended selection.

The language model will provide contextual prior probabilities for candidate letters or words. These linguistic priors will be combined with EEG classification evidence using a probabilistic inference mechanism.

Conceptually:

\[
P(c\mid EEG,context)
\propto
P(EEG\mid c)P(c\mid context)
\]

Where:

- \(c\) represents a candidate character, word or command.
- \(P(EEG\mid c)\) represents the EEG classifier's likelihood.
- \(P(c\mid context)\) represents the language-model prior.
- \(P(c\mid EEG,context)\) represents the resulting posterior probability.

This allows the system to favour linguistically plausible targets without relying exclusively on language-model predictions.

Gaze will be considered in relation to visual attention and target fixation where appropriate. The EEG response remains the primary P300 selection signal.

### 3. Confidence-Gated Interface Assertiveness

The interface will dynamically change how prominently word predictions are displayed according to their confidence.

Three operational states are proposed:

**Introverted — Low Confidence**

- Displays the standard character and command matrix.
- Suppresses weak or ambiguous word predictions.
- Avoids unnecessary visual search and verification overhead.

**Ambiverted — Medium Confidence**

- Displays the three most suitable word completions directly within the matrix.
- Allows the user to select a predicted word without shifting visual attention to a separate prediction window.

**Extraverted — High Confidence**

- Promotes the strongest prediction to a larger, more prominent selection target.
- Reduces the selection effort associated with accepting a highly confident suggestion.
- May deprioritise less relevant alternatives.

The confidence decision will consider both linguistic certainty and EEG decoder confidence. Language-model probability alone will not be treated as proof that a suggestion is the user's intended message.

### 4. Error-Aware Prediction Selection

Conventional predictive spellers frequently rank word suggestions using maximum probability.

However, an incorrect word selection in a BCI can be expensive. The user may need to perform multiple additional selections to undo the error and re-enter the intended text.

This project proposes an expected-cost minimisation algorithm.

Rather than selecting the word with the highest probability, the algorithm will consider:

- The probability that the suggested word is intended.
- The effort saved when the prediction is accepted correctly.
- The number of selections required to reject or correct an incorrect prediction.
- The effort required to continue spelling the intended message.
- The cost of undo and backspace operations.

A simplified expected-cost formulation is:

\[
E[C(a)] =
P(\text{correct}\mid a)C_{\text{correct}}(a)
+
P(\text{incorrect}\mid a)C_{\text{recovery}}(a)
\]

Where:

- \(a\) represents a candidate prediction or interaction.
- \(C_{\text{correct}}\) represents the cost of accepting the prediction correctly.
- \(C_{\text{recovery}}\) represents the cost of recovering from an incorrect prediction.

The selected action will minimise expected communication cost.

The algorithm must account for the cost of communicating the intended message, rather than simply favouring short or generic words because they are cheaper to select.

An explicit UNDO or backspace mechanism will also be incorporated to reduce the consequences of incorrect selections.

### 5. Entropy-Driven Adaptive Flashing

Conventional P300 spellers generally intensify rows and columns using a pseudo-random stimulus sequence.

However, uniform stimulus presentation does not account for the linguistic context of the message. Some letters may be substantially more probable than others given the preceding text.

The proposed system will use language-model probabilities to inform stimulus prioritisation.

For example, after the user enters:

> I want ...

The model may assign greater probability to letters associated with likely continuations such as *tea*, *coffee* or *water*.

These probabilities can be aggregated across the characters contained within each row or column to estimate their linguistic relevance.

The stimulus controller will then use these estimates to adjust the prioritisation of candidate rows and columns.

The system will also use EEG decoder confidence to determine whether additional stimulus repetitions are necessary.

A dynamic stopping strategy will terminate stimulus intensification when the posterior confidence exceeds a specified threshold, rather than requiring a fixed number of repetitions.

An example threshold for investigation is:

\[
P(c_{\text{best}}\mid EEG,context)\geq 0.95
\]

The stimulus sequence must nevertheless preserve the pseudo-random presentation and oddball properties required for reliable P300 responses. Excessively frequent presentation of likely targets could reduce target rarity and compromise the EEG signal.

Consequently, language-model-based stimulus prioritisation will be investigated alongside constraints on stimulus frequency, ordering and target probability.

## Evaluation Metrics

The proposed system will be evaluated using measures that account for both communication efficiency and selection accuracy.

| Metric | Purpose |
|---|---|
| Output Characters per Minute (OCM) | Measures the rate of correctly produced text, including time spent correcting errors. |
| Keystroke Savings (KS) | Measures the reduction in selections compared with character-by-character entry. |
| Mutual Information (MI) | Evaluates information transfer while accounting for non-uniform target probabilities and empirical error patterns. |
| Perplexity | Evaluates the predictive performance of the language model. |
| Selection Accuracy | Measures the proportion of correctly classified targets. |
| Expected Communication Cost | Estimates the interaction effort associated with accepting predictions and recovering from errors. |

The evaluation will consider the trade-off between communication speed, selection accuracy, prediction reliability and interaction overhead.

---

## Baseline Comparisons

Three principal configurations will be investigated:

**Baseline 1 — Conventional P300 Speller**

- Character-only matrix.
- Uniform linguistic priors.
- Fixed stimulus presentation.
- No word prediction.

**Baseline 2 — Conventional Predictive Speller**

- In-matrix word predictions.
- Language-model-based probability ranking.
- Standard or fixed stimulus presentation.
- No expected-cost selection.

**Proposed System**

- In-matrix word predictions and commands.
- Modified Kneser–Ney trigram language model.
- EEG likelihoods combined with linguistic priors.
- Three-state confidence-gated interface assertiveness.
- Expected-cost minimisation for word prediction.
- Entropy-informed adaptive stimulus prioritisation.
- Dynamic stopping based on posterior confidence.
- Explicit error recovery through undo and backspace.

These comparisons will help identify the contribution of each proposed component to overall system performance.

---

## Expected Outcome

The expected outcome is a predictive-text BCI interface that uses contextual language modelling and EEG classification to reduce the interaction effort required for communication.

Rather than treating language prediction, stimulus presentation and interface design as independent components, the project will investigate how they can work together.

The central hypothesis is that combining context-aware word prediction, error-sensitive selection and confidence-driven stimulus control can improve communication efficiency without relying solely on increasingly complex language models.

The project will evaluate whether these techniques can reduce selection requirements while maintaining reliable P300 classification and a usable interface.

---

## References

Vertanen, K. and Kristensson, P. O. (2011). *The Imagination of Crowds: Conversational AAC Language Modeling using Crowdsourcing and Large Data Sources*. Proceedings of EMNLP 2011, pp. 700–711.

Dataset: https://aactext.org/imagine/

Licence: https://creativecommons.org/licenses/by/4.0/