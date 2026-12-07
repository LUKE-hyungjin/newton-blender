# Review

Rendered `renders/newton-blender-launch.mp4`: 39.5 s, 1920x1080, 30 fps, with audio (effects only, no music: no catalog sign-in).
`hyperframes check`: ok, 0 errors. Remaining warnings are dense-lane notes and local nested media timing, which is intended.

Checked frames (snapshots and the rendered file):
- 1.5 s: the default Cloth explosion is visible, label readable.
- 4.5 s: split, both labels readable, NeDO in the accent colour.
- 11, 13.5, 16 s: each verb sits next to the real panel at 2.2x, panel text readable (Type Cloth, Collider stand-in, Solver NeDO and Device Metal, Bake and Live).
- 19 s: Live in the viewport, footnote says 122 ms per frame, shown 3.7x faster.
- 24 s: Mac and Windows side by side, labelled 122 ms and 28 ms per frame.
- 28 s: hero render, no benchmark numbers on it.
- 32.5 s: 27 s vs 61 s, from bench/compare_blender_cloth/RESULTS.md.
- 39.25 s: end card, URL and credits readable.

Honesty checks: no "real-time" anywhere. Live speeds come from the capture logs. The Live motion of Suzanne is scripted through the same code path as moving her with G. The Mac capture is labelled as sped up. Sound levels were measured by the CLI, not listened to.
