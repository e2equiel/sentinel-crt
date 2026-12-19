# Face atlas

`face_atlas.png` (luminance + alpha) and `face_atlas.json` hold the facial
features the `face` screen assembles its head from: six whole faces used as a
base, plus eyes, brows, noses and mouths cut from other portraits.

Every source image is in the **public domain** or released under **CC0** on
Wikimedia Commons. `face_atlas.json` → `sources` lists each one with its
Commons page and licence. They come from:

- Fayum mummy portraits (Roman Egypt, 1st–3rd century)
- Rembrandt self-portraits (17th century)
- Daguerreotypes from the Metropolitan Museum of Art (CC0)
- Franz Xaver Messerschmidt's character heads (18th century)

To rebuild it:

1. `scripts/find_face_sources.py "Category:Fayum mummy portraits" ... > candidates.json`
   lists public-domain/CC0 files in Commons categories.
2. Download each candidate's thumbnail into a folder as `NNN.jpg`, where NNN is
   its index in `candidates.json`.
3. `scripts/build_face_atlas.py RAW_DIR candidates.json OUT_DIR` cuts the
   features. The eye and mouth positions in it are hand-marked for those
   indices; eyes snap to the darkest blob and mouths to the darkest row nearby.
