-- Quarto-Seitenumbrüche in bestehenden QMDs.
function Para(block)
  if pandoc.utils.stringify(block):match("^{{<%s*pagebreak%s*>}}$") then
    if FORMAT == "typst" then
      return pandoc.RawBlock("typst", "#pagebreak(weak: true)")
    end
    if FORMAT == "latex" or FORMAT == "beamer" then
      return pandoc.RawBlock("latex", "\\newpage")
    end
    return {}
  end
end
