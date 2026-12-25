-- Einheitliche Antwortfelder, auch innerhalb hochgestellter Exponenten.
-- Eingerahmte Ergebnisse ohne phantom bleiben unverändert.
function Math(el)
  if not FORMAT:match("typst") then return nil end
  local has_exponent = el.text:match('\\exponentenfeld%f[^%a]')
  local has_square = el.text:find("\\square", 1, true)
  local has_empty_box = el.text:match("\\boxed%s*{%s*\\phantom")
  local has_decimal = el.text:match("%d{,}%d")
  local has_number = el.text:match('\\num{%d+,%d+}')
  if not has_square and not has_empty_box and not has_decimal and not has_exponent and not has_number then return nil end
  if has_number then
    el.text = el.text:gsub('\\num{(%d+),(%d+)}', '\\text{MATERIALNUMBER%1COMMA%2}')
  end
  if has_exponent then el.text = el.text:gsub('\\exponentenfeld%f[^%a]', '\\text{MATERIAL_EXPONENTENFELD}') end
  local content = pandoc.write(pandoc.Pandoc({pandoc.Plain({el})}), "typst")
  if has_exponent then
    content = content:gsub('upright%("MATERIAL_EXPONENTENFELD"%)', '#box(width: 6mm, height: 3.2mm, fill: rgb("#eeeeee"))')
  end
  content = content:gsub("square%.stroked%.tiny",
    '#box(width: 5mm, height: 3.5mm, stroke: none, fill: rgb("#eeeeee"))')
  content = content:gsub('#box%(stroke: black, inset: 3pt, %[%$ #hide',
    '#box(stroke: none, fill: rgb("#eeeeee"), inset: 3pt, [$ #hide')
  -- Das Dezimalkomma ist ein Zahlzeichen, kein Satztrenner.
  if has_number then
    content = content:gsub('upright%("MATERIALNUMBER(%d+)COMMA(%d+)"%)', '%1","%2')
  end
  content = content:gsub('(%d)%s*\\,%s*(%d)', 'upright("%1,%2")')
  return pandoc.RawInline("typst", content:gsub("%s+$", ""))
end
