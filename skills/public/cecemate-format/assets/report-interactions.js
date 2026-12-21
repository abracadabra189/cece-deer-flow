(() => {
  const compare = new Intl.Collator("zh-CN", {numeric:true});
  const number = value => Number(value.replace(/[,，%]/g, ""));
  for (const table of document.querySelectorAll(".cece-report table[data-interactive]")) {
    const body = table.tBodies[0];
    if (!body || !table.tHead || table.tHead.rows.length !== 1) continue;
    const rows = Array.from(body.rows);
    const tools = document.createElement("div");
    tools.className = "cece-tools";
    const input = document.createElement("input");
    input.type = "search";
    input.placeholder = "搜索表格";
    input.setAttribute("aria-label", input.placeholder);
    const count = document.createElement("output");
    tools.append(input, count);
    table.before(tools);
    const values = rows.map(row => row.innerText.toLowerCase());
    function filter() {
      const query = input.value.trim().toLowerCase();
      let matches = 0;
      rows.forEach((row, i) => {
        row.hidden = !values[i].includes(query);
        if (!row.hidden) matches++;
      });
      count.textContent = matches + " / " + rows.length + " 条";
    }
    input.addEventListener("input", filter);
    filter();
    const headers = Array.from(table.tHead.rows[0].cells);
    headers.forEach((th, i) => {
      const button = document.createElement("button");
      button.type = "button";
      const label = th.textContent;
      button.textContent = label + " ↕";
      th.replaceChildren(button);
      button.addEventListener("click", () => {
        const asc = th.getAttribute("aria-sort") !== "ascending";
        headers.forEach(cell => {
          cell.removeAttribute("aria-sort");
          cell.firstChild.textContent = cell.firstChild.textContent.slice(0,-1) + "↕";
        });
        th.setAttribute("aria-sort", asc ? "ascending" : "descending");
        button.textContent = label + (asc ? " ↑" : " ↓");
        const read = row => row.cells[i]?.textContent.trim() ?? "";
        const ordered = [...rows].sort((a,b) => {
          const x = read(a), y = read(b);
          const delta = number(x) - number(y);
          return (asc ? 1 : -1) * (Number.isNaN(delta) ? compare.compare(x,y) : delta);
        });
        for (const row of ordered) body.append(row);
      });
    });
  }
})();
