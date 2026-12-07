GOAL:    A Blender user sees default Cloth fail, sees NeDO solve the same scene inside the real Blender UI on a Mac and on an RTX PC, and goes to the repo.
OUTPUT:  HyperFrames, 1920 x 1080, 30 fps
TIME:    37.5 s x 30 = 1125 frames. No music (no catalog sign-in); effects only, on cuts and landings.
LOOK:    Ground #24272b (Blender's UI grey family), flat, no texture. Panels #2f3237. Ink #f2f2f2. Secondary ink #9aa0a6.
         One accent: cloth blue #3a7bd5, only on the word NeDO, the NeDO number and the end-card mark.
         Display: Inter 700 at 96 px, -2% tracking. Labels: Inter 400 at 30 px, 0 tracking. Numbers: Inter 900 at 200 px.
         Medium: real footage (EEVEE renders from saved bakes; PNG captures of the real Blender UI). No CSS filters on footage.
         Light and depth: none added; footage brings its own.
OBJECTS: Suzanne in clay, three sheets (red #d9483b, yellow #f2b544, blue #3a7bd5), the Blender window with the Newton panels,
         readable at 1.6-2x punch-in (panel text >= 26 px after the push).
MOTION:  Arrivals expo.out 0.5 s; camera punch-ins power2.inOut 0.5 s; exits power3.in 0.25 s. Titles land and hold dead still.
         Split opens in 0.5 s power2.inOut; collapse to one in 0.6 s power2.inOut.
SHOTS:   0-90     HOOK  b_blender_default full frame plays (40 mm layer gap, Self Collision on at defaults). Label "Blender Cloth, default settings, Self Collision on". Whoosh at 0.
         90-225   SPLIT Blender quality 10 (left) and NeDO (right) play side by side. Labels "Blender, quality 10: two layers slide off" / "NeDO: all three layers stay". At 6.3 s
                  the right side takes the frame (collapse). Whoosh at split and collapse.
         225-285  REVEAL title card "NeDO cloth, inside Blender", NeDO in blue, per-word blur in. Dip cut in.
         285-645  PROOF ui_mac in four verbs, each a punch-in on the real panel: "Mark a mesh as Cloth" (Physics tab, Type: Cloth),
                  "Make Collider" (closed stand-in), "Pick NeDO + Metal" (Newton World), "Live: press Play, move a collider".
                  Footnote on Live: "Apple M3 Pro, 122 ms per frame, shown 3.7x faster". Soft click on each verb.
         645-795  PLATFORMS split: Mac live (left) and Windows live (right). Labels "Mac, Apple M3 Pro, Metal: 122 ms/frame (shown 3.7x)"
                  and "Windows, RTX A4000, CUDA: 28 ms/frame (about real time)".
         795-915  PAYOFF hero_nedo full frame, normal speed. Label "Rendered in Blender (EEVEE)". Riser into impact at 26.5 s.
         915-1050 DANCE dance_nedo full frame: the NeDO ballet example (dress and top) baked through the add-on in Blender. Title
                  "A dress and a top, NeDO", credit "Dance motion and garments: NeDO examples (AMASS motion), non-commercial".
         1050-1200 END CARD mark "newton-blender" wipes in, "github.com/LUKE-hyungjin/newton-blender", credits line
                  "NeDO: Zhou, Zhou, Cao, Macklin, Chen. NeDO-Metal: eDeveloperOZ. Newton physics." Hold 2.5 s.
BANNED:  dark void with floating small things; glow; gradients; three cards; title over dimmed screenshot; logo docked in a corner;
         "real-time" or "realtime" anywhere; any number not in bench/compare_blender_cloth/RESULTS.md or the capture logs;
         benchmark numbers on the hero shot; titles drifting after they land.
QA:      frame 60 (explosion visible), 150 (split, both labels readable), 250 (title), 330/420/500/600 (each verb readable),
         720 (both platforms labelled), 850 (hero), 960 (number), 1100 (end card, URL readable).
