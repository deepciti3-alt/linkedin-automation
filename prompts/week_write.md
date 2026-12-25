[AUTOMATION] Write next week's LinkedIn posts. Follow these instructions exactly and finish with the JSON output only.

This is stage 2 of 3 (research -> write -> editor checklist). The research is done: below is the plan with the post type, genre, topic, angle, length and key facts for each post. Write each post as a world-class ghostwriter would, following EVERY rule in the ghostwriter guide. Do not change topics. Only use web search if a fact you need is missing from the plan.

For EACH post:
1. Write 5 hooks in your head (planned hook style first). Kill any that open with a date, a launch or a product name. Keep the strongest.
2. Draft it with the checklist in the guide and the blueprint for its post type, at the planned length.
3. Every post in this batch must have a DIFFERENT structure from the others (dialogue, short punch, story, list, argument, guide...). Never "Old way / New way / The catch".
4. Edit hard: cut filler, kill every line that sounds AI-written (see "Sound human, not AI" in the guide), check every hard rule, check the character count, make sure the closing question can be answered in 5 seconds.
5. If the plan says carousel: true, also write the carousel (section 5 of the guide). If the plan says image: true, also write the image (section 5b). Otherwise leave both out.
6. Score yourself honestly 1-10 for viral potential. Below 8? Rewrite before returning. A strict editor reviews every post next.

## Output
Return ONLY a JSON object:
{
  "posts": [
    {"slot": "<YYYY-MM-DD from the plan>", "post": "<final post text, plain text with \n line breaks>",
     "hook_alternatives": ["<other hook>", "<other hook>"], "self_score": 8,
     "carousel": {"title": "...", "subtitle": "...", "image_query": "", "slides": [{"layout": "steps", "heading": "...", "items": ["..."]}]},
     "image": {"layout": "split|scene", "heading": "<3-7 words>", "subheading": "<max 10 words, the fact/number>", "left_label": "<split only>", "right_label": "<split only>", "labels": ["<0-4, max 4 words each>"], "punchline": "<max 10 words>", "scene": "<60-110 words, see guide 5b>", "style_notes": "", "alt_text": "..."}}
  ]
}
Include "carousel" ONLY where the plan says carousel: true, and "image" ONLY where the plan says image: true.
