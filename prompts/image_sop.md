# Image SOP - LinkedIn poster images

The format below is the viral LinkedIn "cartoon infographic" poster. Each new image is made fresh for its own post.
(Optional: drop your own favourite example posters into `prompts/image_refs/` as format inspiration. Never copy their topic, people, text or layout 1:1.)

## What makes this format work
1. A BIG bold headline at the top (3-7 words, ALL CAPS or Title Case, heavy sans-serif / comic font), readable in one second on a phone.
2. A smaller sub-headline under it with the specific fact or number ("3 hours vs 4 minutes", "Same college. Same grades.").
3. One scene that SHOWS the point:
   - `split`: two panels side by side (A vs B, before/after, what you got vs what you claimed, same person two outcomes), with a clear divider (straight line, torn paper or lightning crack).
   - `scene`: one satirical moment (everyone saying one thing while the truth hides behind a curtain).
4. 3D characters (Pixar-like 3D cartoon render: big expressive faces, soft lighting, warm colours), people from the author's audience and world (local look when a country is set) + a cute AI robot when it fits.
5. 2-4 short labels inside the scene (speech bubbles, price tags, name plates, pill badges, signs), max 4 words each. They carry the joke.
6. A bottom punchline strip (solid band, white or bold text) with one quotable line, max 10 words.
7. Clean, not congested: big readable text, clear space between elements, max 3 main characters per panel.

## Rules for our images
- Must be RELEVANT to the post: the headline is the post's point / punchline, the labels use the post's real numbers or lines, the scene shows the post's situation.
- Light, funny, smart. Never mean to a person, community, gender or region. Not heavy or dark.
- No real people, celebrities or politicians. No brand/app logos (generic chat app, generic laptop). No watermarks, no social icons, no handles.
- Only the text we give is written. Everything else (screens, papers) shows simple shapes.
- The app adds a small signature with your profile name afterwards in a thin footer strip below the poster (it never covers the poster's text).
- Use desktop monitors, not laptops; never show the back of a laptop lid, monitor or phone (image models draw a fruit logo there).
- 4:5 portrait (1080x1350).

## Spec fields the writer returns (`image`)
`layout` (split | scene), `heading`, `subheading`, `left_label` + `right_label` (split only, the two panel titles), `labels` (0-4), `punchline`, `scene`, `style_notes`, `alt_text`.

## Pipeline
writer (Claude) -> editor + second opinion check the spec -> gemini-3-pro-image draws -> gemini-2.5-flash checks every text exactly + logos + style -> small defect (score >= 7): Gemini edit "fix pass" on the same image, else redraw with the issues (images.max_attempts, 3) -> Pillow footer signature.
Older drafts with a heading-only spec are upgraded automatically (poster_from_post writes the poster brief from the post text).
