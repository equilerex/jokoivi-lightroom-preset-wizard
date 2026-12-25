# Decision 001 — Where subject, face and sky masks come from

Date: 25-12-2026 00:01

Status: TRIAL

## Problem

Light on the subject, face and sky is part of most good edits, and the selection has to be made fresh for each photo. LightCraft finds subjects and skies well only with an optional model (SAM 3). It is a 3.4 GB download behind a licence each person accepts themselves, and LightCraft 0.23 has no download address for it built in. Some PCs will have it, some won't.

Checked in the 0.23 source and on 12 photos without the model: "Subject" becomes a soft blob near the middle of the frame, "Sky" also darkens indoor walls and foreheads, and applying a preset never recalculates a detected mask. Only copy and paste between photos does, with the model installed. Neither 0.23 nor 0.24 has a face mask, though both can find faces.

## Options considered

1. LightCraft's own subject and sky masks everywhere.
2. The wizard's own detection everywhere.
3. LightCraft's detection where the model is installed, the wizard's own where it isn't.

## Decision

Option 3, simplified: the wizard always makes the selection itself, and LightCraft can recalculate it where its model is installed. Faces always use the small face finder that ships with the wizard, which needs no download. The wizard's own selections are handed to LightCraft as a "Describe" mask with the result already filled in, so they show without the model and can be recalculated where it exists.

## Why not the alternatives

Option 1 damages photos on every PC without the model. Option 2 ignores the better detection where the person already has it, and hides edits from LightCraft's own mask tools.

## Next step

The handover works: tried with LightCraft 0.23, with clean edges, also through a saved `.lcpreset`. The models are U2-Net-p for the subject and DeepLab MobileNetV2 for the sky, 14 MB together (`scripts/models/README.md`).

Still open: recalculating such a mask on a PC that has SAM 3.
