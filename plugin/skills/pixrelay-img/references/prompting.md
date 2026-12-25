# Writing image prompts (PixRelay)

PixRelay forwards your prompt to Codex's `image_gen` tool verbatim, so visual quality depends entirely on your art direction. Write the prompt in English — except for text that must appear inside the image, which should be quoted verbatim in its own language.

## How much to add

- **When the user was specific:** preserve every detail. Organize it cleanly without injecting unrequested concepts.
- **When the user was vague** (e.g. "画只猫" or "a hero image for my site"): add tasteful art direction where it materially improves the image — medium, composition, lighting, color palette, and intended destination.
- **Never invent** extra characters, logos, brands, slogans, or text that were not requested.
- Take the obvious reading of a vague request rather than interrogating the user.

## Structure

Include only the lines that add signal:

```text
Use case: <photo | product-mockup | illustration | logo-brand | ui-mockup | infographic | poster | sticker | edit | style-transfer>
Asset type: <landing hero, app icon, book cover, social post ...>
Primary request: <one sentence: the core ask>
Input images: <Image 1: edit target; Image 2: style reference>          (only when images[] / -i is passed)
Scene/backdrop: <environment>
Subject: <main subject with concrete details>
Style/medium: <photoreal 50mm | flat vector | watercolor | 3D clay render | ink wash ...>
Composition: <framing + placement, e.g. "subject on right third, clean negative space top-left for title">
Lighting/mood: <golden hour, soft studio, moody low-key ...>
Color palette: <2-4 colors or overall tonal feel>
Text (verbatim): "<exact text>" — <font feel>, <placement>
Constraints: <must keep / must avoid>; no watermark
```

Order matters: scene first, then subject, then specific visual details, then constraints. Use camera vocabulary (lens, angle, depth of field) for photos, and name the physical medium for illustrations.

## Aspect ratio and `size` defaults

| Destination | Ratio | Suggested `size` |
|---|---|---|
| Avatar, icon, square social post, sticker | 1:1 | `1024x1024`, or `512x512` for icons |
| Blog header, OG / social share card | ~1.91:1 | `1200x630` |
| Website hero, slide, video thumbnail | 16:9 | `1920x1080` or `1280x720` |
| Phone wallpaper, story, reel cover | 9:16 | `1080x1920` |
| Poster, flyer, book cover | 3:4 or 2:3 | `1200x1600` |
| Product shot, portrait photo | 4:5 | `1080x1350` |

Without `size`, specify the desired ratio in `Composition` (e.g. "wide 16:9 landscape"). Native output is around 1–1.7 MP; heavy upscaling adds softness and triggers a note.

## Text inside images

- Keep copy short (headlines/labels render much better than dense paragraphs). Quote exact text verbatim. Chinese, Japanese, and Korean render well.
- Specify placement, relative size, and typographic feel (e.g., "bold condensed sans-serif headline centered in the upper third").
- For unusual spellings or brand names, spell them carefully and ask for verbatim lettering.
- If the user did not ask for text, explicitly add `no text`.
- Always inspect text on review; garbled characters are the #1 reason to retry once.

## Recipes

- **Photo / lifestyle:** real location, tactile materials, natural lighting, lens/DOF, `"candid, editorial"` rather than stock look.
- **Product shot:** surface texture, backdrop color, lighting setup (softbox, rim light), `"no logos"` unless provided, leave negative space if used in web layout.
- **Illustration / concept art:** explicit medium + paper/brush texture + palette + detail level. For a series, reuse the exact `Style/medium` line word for word.
- **Logo / icon concept:** bold minimal shapes legible at small sizes, limited palette, centered with generous padding, `transparent: true`. Remind user a production logo should be vectorized.
- **Photo restyle (cartoon, pixel art, anime, watercolor, etc.):** pass the photo in `images` and list everything to keep:

```text
Use case: style-transfer
Primary request: Edit Image 1 — redraw the entire photo as <style>.
Keep: the same people with recognizable faces, expressions, hairstyles and outfits; the same pose, framing and background layout.
Style: <concrete medium details, e.g. 16-bit pixel art with crisp 1-px dark outlines and 32-color palette>
Constraints: no text, no watermark
```

- **Sticker / cutout:** set `transparent: true` and write `"isolated on a fully transparent background"`. Add `"thick white die-cut sticker border"` for stickers.

## Editing rules (`images` / `-i`)

- Pass `images: ["last"]` (MCP) or `-i last` (CLI) to edit the latest generated image seamlessly.
- Start with `Edit Image 1: <what changes>.` followed immediately by `Keep: <what stays identical>` (identity, face, pose, framing, colors, typography, background).
- Change one major aspect per round, and repeat the unchanged list verbatim across rounds so details do not drift.
- Style reference only: `Use Image 2 only as a style reference (palette, brushwork, lighting); do not copy its subject or layout.`
- Compositing: `Place the object from Image 2 onto the surface in Image 1; match perspective, scale, lighting, and contact shadows.`

## Always avoid

Watermarks, signatures, unrequested text/logos, cluttered framing, imitating named living artists, and realistic fabricated depictions of real identifiable people.
