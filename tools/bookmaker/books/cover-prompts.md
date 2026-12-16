# Cover art prompts

How a painted cover is made:

1. Make the picture with any AI image tool (ChatGPT, Midjourney, Gemini, Firefly, ...) from the prompt below.
2. Save it as `cover-art.png` (or `.jpg` / `.webp`) inside the book's folder, next to `book.toml`.
3. Run `python -m bookmaker build books/<slug> --out out`. The tool puts the title, the author, the genre label and
   the Book Journey mark over the picture, so the picture itself must have **no text**.

If a book has no `cover-art.*` file, the tool makes the plain coloured cover as before.

## Rules for every cover

- Portrait, **2:3** (for example 2048x3072). The cover is 1200x1800. Smaller than 1200x1800 gets a warning (soft on
  phones); smaller than 800x1200 is refused. If the tool gives you a smaller picture, upscale it first.
- **No text, letters, numbers, logos, signatures or watermarks** in the picture. The tool adds the title. AI tools
  often write gibberish text; if you see any, regenerate or paint it out.
- **Keep the top third calm and dark.** The title sits there. The bottom 20% should also be quiet (the author's name).
  The scene's focus belongs in the middle.
- No real person's face. Use silhouettes, backs, hands, objects and places. (The authors lived in the 1900s, and some
  of these works are about real history; do not make up portraits.)
- One style for the whole shelf, so the library looks like one family. The style line is at the top of each prompt.
- Check the tool's terms allow commercial use of what it makes, and keep the prompt and the tool's name in a note.
  The law on who owns AI pictures is unsettled, so do not reuse someone else's cover as a reference.
- Add the finished file to the repository only when you are happy with it. Each one is a few MB.

Style line used in all prompts (copy it as it is):

> Premium book cover illustration, rich painterly digital art, cinematic lighting, deep saturated colours, soft film
> grain, subtle texture, vertical 2:3 composition, no text, no letters, no logo, no watermark.

---

## Oʻtkan kunlar  (`books/otkan-kunlar/`)

A love story set in the 1850s in Margʻilon and Tashkent. Palette follows the novel colour (violet, deep indigo, warm gold).

```text
Premium book cover illustration, rich painterly digital art, cinematic lighting, deep saturated colours, soft film grain, subtle texture, vertical 2:3 composition, no text, no letters, no logo, no watermark.

A 19th-century Central Asian city at dusk, the Fergana valley: flat clay rooftops, a tall turquoise-tiled minaret and a carved wooden gate in the distance, warm lamplight in a few windows. In the middle, two silhouettes of a young man in a long chapan and tubeteika and a young woman in a long dress and headscarf stand apart on a rooftop, seen from behind, a little space between them, looking at the glowing horizon. A caravan of camels crosses the far hills. Sky: deep indigo and violet at the top fading to burning amber and gold at the horizon. Romantic, longing, quiet. The top third of the image is a calm dark indigo night sky with a few faint stars and no objects. The bottom fifth is dark and simple.
```

Not wanted: faces, modern buildings, wires, any writing.

## Kecha va kunduz  (`books/kecha-va-kunduz/`)

A novel of the 1910s and 1920s about the old order and the new, and a young woman's fate. The cover should look different from
Oʻtkan kunlar even though both are novels: cooler, split between night and day.

```text
Premium book cover illustration, rich painterly digital art, cinematic lighting, deep saturated colours, soft film grain, subtle texture, vertical 2:3 composition, no text, no letters, no logo, no watermark.

A traditional Uzbek courtyard gate (carved wooden doors, mud-brick walls) in the early 20th century. The image is divided down the middle by the doorway: on the left it is deep blue night with a crescent moon, a lit oil lamp and long shadows; on the right it is a pale gold sunrise with warm light spilling through the open door. In the doorway stands the silhouette of a young woman in a long dress and light headscarf, seen from behind, holding the edge of the door, looking out toward the morning. A few cotton-field plants and a distant poplar tree. Mood: sorrow turning into hope, solemn and gentle. The top third is a calm dark blue-teal night sky with no objects. The bottom fifth is dark ground, simple.
```

Not wanted: faces, modern objects, any writing, red flags or political symbols.

## Padarkush  (`books/padarkush/`)

The first Uzbek play (1913): a warning about ignorance and the value of education. A stage-like, dramatic cover.

```text
Premium book cover illustration, rich painterly digital art, cinematic lighting, deep saturated colours, soft film grain, subtle texture, vertical 2:3 composition, no text, no letters, no logo, no watermark.

A dim room in an old merchant's house in Samarkand, 1910s, like a theatre stage. Heavy dark curtains frame the scene. At the centre, a single pool of warm light falls on an empty carved wooden chair with a rich quilted chapan draped over it and a copper teapot beside it on a carpet. In the foreground, an open book lies in the light on the floor, its pages glowing softly, and a small oil lamp stands next to it. Beyond the window, a blue dusk and the faint domes of a madrasa. Mood: tension and warning, quiet drama, rose and midnight blue colours. The top third is a calm dark blue curtain and shadow with no objects. The bottom fifth is dark floor, simple.
```

Not wanted: people's faces, violence, blood, weapons, any writing.

---

## Afterwards

- Look at the result on a phone-sized screen, next to the covers of the other books.
- If the title is hard to read, the top of the picture is too bright or busy: regenerate it with a darker top.
- Reference points worth looking at: mutolaa's covers (dark, cinematic, one central subject, the title across the top).
  Use them for mood only; never feed their covers to the generator as an image reference.
