// reporter pptx theme (skills/pick-template/templates/pptx/<name>.json) -> pptxgenjs THEME for the pptx skill's structured decks.
//   const { loadTheme } = require("<快照>/skills/make-pptx/reporter_theme.js");
//   const { THEME, raw } = loadTheme("<快照>/skills/pick-template/templates/pptx/default.json");
//   pres.layout = "LAYOUT_WIDE"; pres.theme = { headFontFace: THEME.headFontFace, bodyFontFace: THEME.bodyFontFace };
//   ... await pres.writeFile({ fileName }); await applyTheme(fileName, THEME);
// raw keeps the json (colors without "#", sizes, footer) for hex-only options such as valGridLine.color.
const fs = require("fs");

function loadTheme(jsonPath) {
  const raw = JSON.parse(fs.readFileSync(jsonPath, "utf8"));
  const c = raw.colors;
  const THEME = {
    name: `reporter-${raw.name}`,
    headFontFace: raw.fonts.title,
    bodyFontFace: raw.fonts.body,
    colors: {
      dk1: c.text, lt1: c.bg, dk2: c.muted, lt2: c.subtle,
      accent1: c.accent, accent2: c.ok, accent3: c.risk, accent4: c.border, accent5: c.muted, accent6: c.text,
      hlink: c.accent, folHlink: c.muted,
    },
  };
  return { THEME, raw };
}

module.exports = { loadTheme };
