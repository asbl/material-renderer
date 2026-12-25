-- HTML-Ausgabe: kurze Typst-Rohtexte ohne Typst-Code (z. B. typografische Anführungszeichen
-- `“`{=typst}) als Text übernehmen statt sie zu verwerfen. Echter Typst-Code bleibt draußen.
-- Code-Erkennung als einfache Zeichensuche (plain find), damit die Menge prüfbar bleibt;
-- % (Typst-Kommentar) zählt ausdrücklich mit.
local CODE_CHARS = "#%[]{}\\$<>"

local function enthaelt_code(text)
  for i = 1, #text do
    if CODE_CHARS:find(text:sub(i, i), 1, true) then
      return true
    end
  end
  return false
end

function RawInline(el)
  if el.format == "typst" and el.text ~= "" and not enthaelt_code(el.text) and #el.text <= 40 then
    return pandoc.Str(el.text)
  end
end
