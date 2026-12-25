-- Überschriften und Tabellen wie in den bestehenden Typst-Vorlagen setzen.
function Pandoc(doc)
  local shift = doc.meta["material-typst-shift-headings"]
  local horizontalrule = doc.meta["material-typst-horizontalrule"]
  doc.meta["material-typst-shift-headings"] = nil
  doc.meta["material-typst-horizontalrule"] = nil
  return doc:walk({
    Header = function(header)
      if shift then
        header.level = math.max(1, header.level - 1)
        return header
      end
    end,
    Table = function(tbl)
      if not tbl.classes:includes("typst:no-figure") then
        tbl.classes:insert("typst:no-figure")
      end
      return tbl
    end,
    HorizontalRule = function()
      if horizontalrule then
        return pandoc.RawBlock("typst", "#horizontalrule")
      end
    end,
  })
end
