# Face portraits

`faces.png` packs twelve portraits as 256×320 grey cells, all warped so the eyes
and mouth sit on the same points (listed in `faces.json`). The `face` screen
cuts a mask into cells and fills each one from a different portrait; because
they share a template, every feature lands where it belongs.

Every source is in the **public domain** or released under **CC0** on
Wikimedia Commons; `faces.json` → `sources` lists each with its page and
licence. They come from Fayum mummy portraits (Roman Egypt), Rembrandt,
a Metropolitan Museum daguerreotype (CC0) and Franz Xaver Messerschmidt's
character heads (the yawning one lends the inside of the mouth).

To rebuild:

1. `scripts/find_face_sources.py "Category:Fayum mummy portraits" ... > candidates.json`
   lists public-domain/CC0 files in Commons categories.
2. Download each candidate's thumbnail into a folder as `NNN.jpg` (its index in
   `candidates.json`).
3. `scripts/build_face_textures.py RAW_DIR candidates.json sentinel/assets/face 000 003 ...`
   aligns the chosen ids. Eye and mouth marks are hand-placed in
   `scripts/build_face_atlas.py` (`A`); eyes snap to the pupil, mouths to the lip line.
