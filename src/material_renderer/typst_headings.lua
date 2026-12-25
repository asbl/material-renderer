-- Die Gliederung vor den Filtern prüfen, die Klausur- und Folienüberschriften
-- in eigene Typst-Blöcke umwandeln.
function Pandoc(doc)
  local has_top_heading = false
  doc:walk({Header = function(header)
    has_top_heading = has_top_heading or header.level == 1
  end})
  doc.meta["material-typst-shift-headings"] = not has_top_heading
  return doc
end
