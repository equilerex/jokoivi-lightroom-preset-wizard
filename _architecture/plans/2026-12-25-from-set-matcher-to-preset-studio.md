# From set matcher to preset studio

Session: 25-12-2026 00:01. Status: agreed goals, build not started.

## Context

The window grew around one job: put a style on a set. The goals are wider ([ARCHITECTURE.md](../ARCHITECTURE.md)), and the learning step currently hands back the person's own presets as styles, which is close to copying. This plan covers the gap.

## Where each part stands

| Part | Works today | Missing |
|---|---|---|
| Create | Only by chatting with Claude Code through the skill. Six built-in looks | A request box in the window, with changes by follow-up request |
| Auto edit | Exposure, highlights, shadows, skin, dark faces. Sets also whites, blacks, vibrance | Contrast, whites, blacks and vibrance for single photos. Light on subject and sky |
| Learn | Reads presets, groups them, names them after the originals | Taste as something that can be reused: new presets from it, and an influence on the auto edit |
| Window | Pick photos, choose results, save, add to LightCraft, learn, match a set | The three jobs as clear choices |

## Auto edit

All basics are corrected per photo in the same render and measure loop. Masks come after the whole photo is right, and each one has a purpose that can be measured: the subject separates from its background, a face is readable, a bright sky keeps its detail. No confident detection means no mask.

## Learn

A taste profile is made from all presets the person chooses: which basics they favour, how they treat blacks and highlights, colour shifts per colour, grading, curve shape, and how much these vary. It has two uses:

- **New presets.** Combine and vary what they do often, render the candidates on their photos, drop those too close to an existing preset or to each other, and show the rest.
- **Auto edit without direction.** The profile sets the targets: how bright, how deep the blacks, how colourful. The per-photo correction stays in charge of what the photo needs.

With few presets the profile is weak. Say so in the window instead of pretending.

## Create from a request

The request goes to Claude Code when it is installed on the PC, using the person's own subscription, with the existing skill as its instructions. Otherwise the window copies a ready request to paste into any Claude chat and accepts the answer. The answer is a recipe, checked and rendered like any other. Whether Claude Code can be called this way from the window is untested.

## Build order

1. Auto edit: remaining basics, then subject, face and sky light
2. Taste profile, first steering the auto edit, then making new presets
3. Request box
4. Window rearranged around the three jobs, tested by clicking through it in LightCraft
