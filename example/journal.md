# Example: a classifier trained on synthetic images

**Goal (2026-03-01):** a classifier trained only on synthetic images matches one trained on real images.

**Strategy:** improve the generator one idea at a time; every idea gets a rule before its results.

## At a glance

*(2026-03-20)*

- **Best so far:** generator + augmentation: 84% test accuracy (5 seeds); real images 91%.
- **Latest:** mixing images (mixup) did not help and was dropped (E4). A larger generator is running (E5).
- **Running:** larger generator (E5).
- **Next:** class-balanced sampling.

## Map of the project

![the project as a subway map](subway.png)

## Plan

1. Close the gap to real images. 2. Then rebalance rare classes.

## Contents

<!-- contents:begin -->
- [At a glance](#at-a-glance) · [Map of the project](#map-of-the-project) · [Plan](#plan) · [Decision log](#decision-log)
- Entries (newest first):
  - [E5 A larger generator](#e5-a-larger-generator)
  - [E4 Mixing images (mixup)](#e4-mixing-images-mixup)
  - [E3 How far are synthetic images from real ones?](#e3-how-far-are-synthetic-images-from-real-ones)
  - [E2 Augmentation](#e2-augmentation)
  - [E1 Baseline](#e1-baseline)
<!-- contents:end -->

## Decision log

<details><summary>Rules fixed before results, and their outcomes</summary>

| Date | Where | Rule or choice (fixed beforehand) | Outcome |
|---|---|---|---|
| 2026-03-05 | E2 | keep augmentation if its 5-seed mean beats the baseline and the 95% CI of the difference is above 0 | +4.1 (CI +2.0 to +6.2) → kept |
| 2026-03-12 | E4 | keep mixup if it beats augmentation alone by the same rule | −0.8 (CI −2.9 to +1.3) → dropped |
| 2026-03-19 | E5 | keep the larger generator if it beats the current method by the same rule | running |

</details>

---

## Entries (newest first)

## E5 A larger generator

*2026-03-19 · 10,000 images · [`big.yaml`](../configs/big.yaml) · commit `5e5e5e5`, jobs 105 (generate), 106 (train) · running*

**Question.** Does a generator twice as large close more of the gap?

**Method.** Same recipe, generator width ×2.

**Rule** (decision log): kept if its 5-seed mean beats the current method and the CI is above 0.

---

## E4 Mixing images (mixup)

*2026-03-12 · 10,000 images · [`mixup.yaml`](../configs/mixup.yaml) · commit `4d4d4d4`, job 104 · done*

**Answer:** mixup does not help: −0.8 points (95% CI −2.9 to +1.3, 5 seeds), so it is dropped.

**Question.** Does mixing pairs of synthetic images help?

**Result.** 83.2% vs 84.0% test accuracy (5 seeds).

---

## E3 How far are synthetic images from real ones?

*2026-03-08 · 2,000 images · [`dist.yaml`](../configs/dist.yaml) · commit `3c3c3c3`, job 103 · done*

**Answer:** synthetic images are easy to tell apart from real ones (a linear classifier finds them 97% of the time).

**Question.** Is there a measurable gap that a new loss could close?

**Result.** Detection accuracy 97% (chance 50%).

---

## E2 Augmentation

*2026-03-05 · 10,000 images · [`aug.yaml`](../configs/aug.yaml) · commit `2b2b2b2`, job 102 · done*

**Answer:** augmentation helps: +4.1 points (95% CI +2.0 to +6.2, 5 seeds), so it is kept.

**Question.** Does random cropping and flipping during training help?

**Result.** 84.0% vs 79.9% test accuracy (5 seeds).

---

## E1 Baseline

*2026-03-01 · 10,000 images · [`base.yaml`](../configs/base.yaml) · commit `1a1a1a1`, job 101 · done*

**Answer:** trained only on synthetic images, the classifier reaches 79.9% test accuracy (5 seeds); real images 91.0%.

**Question.** Where do we start from?

**Method.** ResNet-18, 100 epochs, 5 seeds.

**Result.** 79.9% ± 1.2 (synthetic), 91.0% ± 0.6 (real).
