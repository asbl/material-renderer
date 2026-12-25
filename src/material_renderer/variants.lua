-- Runs before worksheet layout, for PDF and HTML alike.
function Pandoc(doc)
  local str = pandoc.utils.stringify
  local level = str(doc.meta["mw-level"])
  local answers = doc.meta["mw-answers"] == true
  local lines = doc.meta["mw-lines"] == true and not FORMAT:match("^html")
  doc.meta["mw-lines"] = nil
  local tasks = doc.meta["mw-exercises"]
  doc.meta["mw-level"], doc.meta["mw-answers"], doc.meta["mw-exercises"] = nil, nil, nil
  local seen = {}
  local function include(div)
    local target = div.attributes.variante
    if target and target ~= "basis" and target ~= "standard" and target ~= "erweiterung" then
      error("Unbekannte Variante: " .. target)
    end
    return not target or target == level
  end
  -- Remove entire subtrees before inspecting the selected tasks.
  doc = doc:walk({traverse="topdown", Div=function(div)
    if not include(div) then return {}, false end
    div.attributes.variante = nil
    return div
  end})
  doc = doc:walk({traverse="topdown", Div=function(div)
    local generated = div.classes:includes("teilbarkeit")
    if not generated and not div.classes:includes("variantenaufgabe") then return nil end
    if div.identifier == "" or seen[div.identifier] then error("Aufgaben-ID fehlt oder ist doppelt") end
    seen[div.identifier] = true
    if generated then
      if not tasks or #tasks == 0 then error("Teilbarkeit im Frontmatter fehlt") end
      for i, row in ipairs(tasks) do
        local n, d, q, r = str(row.n), str(row.d), str(row.q), str(row.r)
        local text = "Ist " .. n .. " durch " .. d .. " teilbar?"
        if answers then
          text = text .. (r == "0" and " Ja. " or " Nein. ") .. n .. " = " .. q .. " × " .. d .. " + " .. r
        end
        div.content:insert(pandoc.Para(pandoc.Inlines(i .. ". " .. text)))
        if lines and not answers then
          div.content:insert(pandoc.Para(pandoc.Inlines("[Schreiblinien 1]")))
          div.content:insert(pandoc.Para(pandoc.Inlines("[Abstand 4mm]")))
        end
      end
    else
      local count = 0
      for _, block in ipairs(div.content) do
        if block.t == "Div" and block.classes:includes("musterantwort") then count = count + 1 end
      end
      if count ~= 1 then error("Genau eine Musterantwort erforderlich: " .. div.identifier) end
    end
    return div.content
  end})
  if answers then
    doc.blocks:insert(1, pandoc.Para({pandoc.Strong({pandoc.Str("Lösungen")})}))
  end
  return doc:walk({Div=function(div)
    if div.classes:includes("musterantwort") then
      if not answers then return {} end
      return div.content
    end
  end})
end
