(function () {
  "use strict";

  const state = {
    editing: false,
    dirty: false,
    revision: 0,
    exportedRevision: 0,
    selectedRow: null,
    toastTimer: null,
    factGroupCounter: 0,
  };

  const EDITABLE_SELECTOR = ".editable";
  const LOCKED_EDIT_AREAS = ".page-header, .page-footer";
  const PAGE_SELECTOR = "section.page";
  const INDIVISIBLE_PAGE_CONTENT = "svg, img, .chart-box, .metric-strip, .side-card, .policy-box";

  function all(selector, root) {
    return Array.from((root || document).querySelectorAll(selector));
  }

  function one(selector, root) {
    return (root || document).querySelector(selector);
  }

  function cleanText(value) {
    return String(value || "").replace(/\u00a0/g, " ").replace(/[ \t]+/g, " ").trim();
  }

  function reportMonth() {
    const period = cleanText((one(".period") || {}).textContent);
    const title = cleanText(document.title);
    const match = (period + " " + title).match(/(20\d{2})[- 年](\d{1,2})/);
    if (!match) return "undated";
    return match[1] + "-" + String(Number(match[2])).padStart(2, "0");
  }

  function exportFilename(extension) {
    return reportMonth() + "-healthcare-monthly-report." + extension;
  }

  function showToast(message, tone) {
    const toast = one("#reportExportToast");
    if (!toast) return;
    window.clearTimeout(state.toastTimer);
    toast.textContent = message;
    toast.dataset.tone = tone || "info";
    toast.hidden = false;
    state.toastTimer = window.setTimeout(function () {
      toast.hidden = true;
    }, 4200);
  }

  function markDirty() {
    state.dirty = true;
    state.revision += 1;
  }

  function markExported(revision) {
    state.exportedRevision = revision;
    if (state.revision === revision) state.dirty = false;
  }

  function isLockedEditable(element) {
    return Boolean(element.closest(LOCKED_EDIT_AREAS));
  }

  function editableElements() {
    return all(EDITABLE_SELECTOR).filter(function (element) {
      return !isLockedEditable(element);
    });
  }

  function pageFooter(page) {
    return one(":scope > .page-footer", page);
  }

  function pageBoundary(page) {
    const footer = pageFooter(page);
    return footer ? footer.getBoundingClientRect().top - 8 : page.getBoundingClientRect().bottom - 48;
  }

  function pageContentNodes(page) {
    const continuation = one(":scope > .continuation-content", page);
    if (continuation) return Array.from(continuation.children).filter(function (node) {
      return !node.matches("[data-editor-ui]");
    });
    return Array.from(page.children).filter(function (node) {
      return !node.matches(".top-rule, .page-header, .page-footer, [data-editor-ui]");
    });
  }

  function pageIsOverflowing(page) {
    const boundary = pageBoundary(page);
    return pageContentNodes(page).some(function (node) {
      return node.getBoundingClientRect().bottom > boundary + 1;
    });
  }

  function ensureOriginalPageMarkers() {
    all(PAGE_SELECTOR).forEach(function (page) {
      if (!page.dataset.userContinuation) page.dataset.originalPage = "true";
    });
  }

  function renumberPages() {
    let pageNumber = 0;
    all(PAGE_SELECTOR).forEach(function (page) {
      const center = one(":scope > .page-footer .center", page);
      if (!center) return;
      if (cleanText(center.textContent).includes("目录")) return;
      pageNumber += 1;
      center.textContent = "-" + pageNumber + "-";
    });
  }

  function recordIds(root) {
    return all("[data-record-id]", root || document).map(function (element) {
      return element.getAttribute("data-record-id") || "";
    }).filter(Boolean).sort();
  }

  function recordIdsAreUnique(root) {
    const ids = recordIds(root);
    return ids.length === new Set(ids).size;
  }

  function sameRecordIds(before, after) {
    return before.length === after.length && before.every(function (value, index) {
      return value === after[index];
    });
  }

  function tableHeaders(table) {
    return all("thead th", table).map(function (cell) {
      return cleanText(cell.textContent);
    });
  }

  function isFactTable(table) {
    const headers = tableHeaders(table);
    return headers[0] === "序号" && headers[1] === "日期";
  }

  function validDate(value) {
    const match = cleanText(value).match(/^(20\d{2})-(\d{2})-(\d{2})$/);
    if (!match) return false;
    const date = new Date(Date.UTC(Number(match[1]), Number(match[2]) - 1, Number(match[3])));
    return date.getUTCFullYear() === Number(match[1]) &&
      date.getUTCMonth() === Number(match[2]) - 1 &&
      date.getUTCDate() === Number(match[3]);
  }

  function factRows(table) {
    return all("tbody tr", table).filter(function (row) {
      return all("td", row).length > 1;
    });
  }

  function normalizeFactTables(showErrors) {
    let firstInvalid = null;
    all("table.report-table").filter(isFactTable).forEach(function (table) {
      const body = one("tbody", table);
      const rows = factRows(table);
      rows.forEach(function (row) {
        row.classList.remove("validation-error");
        const dateCell = all("td", row)[1];
        const value = cleanText(dateCell && dateCell.textContent);
        if (value && value !== "—" && !validDate(value)) {
          row.classList.add("validation-error");
          if (!firstInvalid) firstInvalid = dateCell;
        }
      });
      if (firstInvalid) return;
      rows.sort(function (left, right) {
        const leftValue = cleanText(all("td", left)[1].textContent);
        const rightValue = cleanText(all("td", right)[1].textContent);
        const leftKey = leftValue && leftValue !== "—" ? leftValue : "9999-99-99";
        const rightKey = rightValue && rightValue !== "—" ? rightValue : "9999-99-99";
        return leftKey.localeCompare(rightKey);
      });
      rows.forEach(function (row, index) {
        const cells = all("td", row);
        cells[0].textContent = String(index + 1);
        body.appendChild(row);
      });
    });
    if (firstInvalid && showErrors) {
      firstInvalid.focus();
      showToast("日期必须为 YYYY-MM-DD；缺失日期请填写 —。", "error");
    }
    return !firstInvalid;
  }

  function clearRowSelection() {
    all("tr.row-selected").forEach(function (row) {
      row.classList.remove("row-selected");
    });
    state.selectedRow = null;
    all("[data-action='delete-row']").forEach(function (button) {
      button.disabled = true;
    });
  }

  function selectRow(row) {
    clearRowSelection();
    if (!row || !state.editing) return;
    row.classList.add("row-selected");
    state.selectedRow = row;
    const table = row.closest("table");
    const controls = table && table.nextElementSibling;
    const button = controls && one("[data-action='delete-row']", controls);
    if (button) button.disabled = false;
  }

  function emptyFactRow(table) {
    const headers = tableHeaders(table);
    const row = document.createElement("tr");
    row.dataset.recordId = "manual-" + Date.now().toString(36);
    headers.forEach(function (header, index) {
      const cell = document.createElement("td");
      cell.className = index === 0 || index === 1 || header === "来源" ? "center editable" : "editable";
      cell.textContent = index === 0 ? String(factRows(table).length + 1) : "—";
      cell.setAttribute("contenteditable", "true");
      row.appendChild(cell);
    });
    return row;
  }

  function addFactRow(table) {
    const body = one("tbody", table);
    const placeholder = one("tbody td[colspan]", table);
    if (placeholder) placeholder.closest("tr").remove();
    const row = emptyFactRow(table);
    body.appendChild(row);
    selectRow(row);
    markDirty();
    all("td", row)[1].focus();
    showToast("已添加事实行；请补充日期、内容和来源链接。", "info");
  }

  function addEmptyPlaceholder(table) {
    if (factRows(table).length) return;
    const row = document.createElement("tr");
    const cell = document.createElement("td");
    cell.className = "center editable";
    cell.colSpan = tableHeaders(table).length;
    cell.textContent = "本月暂无已录入记录";
    cell.setAttribute("contenteditable", state.editing ? "true" : "false");
    row.appendChild(cell);
    one("tbody", table).appendChild(row);
  }

  function deleteSelectedRow(table) {
    if (!state.selectedRow || state.selectedRow.closest("table") !== table) return;
    if (!window.confirm("确认删除选中的事实行？")) return;
    state.selectedRow.remove();
    state.selectedRow = null;
    addEmptyPlaceholder(table);
    normalizeFactTables(false);
    markDirty();
    const button = one("[data-action='delete-row']", table.nextElementSibling);
    if (button) button.disabled = true;
    showToast("已删除选中的事实行。", "info");
  }

  function installTableControls() {
    all("table.report-table").filter(isFactTable).forEach(function (table) {
      if (table.nextElementSibling && table.nextElementSibling.matches("[data-table-controls]")) return;
      const controls = document.createElement("div");
      controls.dataset.tableControls = "true";
      controls.dataset.editorUi = "true";
      controls.className = "table-edit-controls";
      const addButton = document.createElement("button");
      addButton.type = "button";
      addButton.dataset.action = "add-row";
      addButton.textContent = "＋ 添加一行";
      const deleteButton = document.createElement("button");
      deleteButton.type = "button";
      deleteButton.dataset.action = "delete-row";
      deleteButton.textContent = "删除选中行";
      deleteButton.disabled = true;
      addButton.addEventListener("click", function () { addFactRow(table); });
      deleteButton.addEventListener("click", function () { deleteSelectedRow(table); });
      controls.appendChild(addButton);
      controls.appendChild(deleteButton);
      table.insertAdjacentElement("afterend", controls);
    });
  }

  function removeTableControls() {
    all("[data-table-controls]").forEach(function (controls) {
      controls.remove();
    });
    clearRowSelection();
  }

  function primarySectionTitle(page) {
    return one(":scope > .section-title", page) || one(":scope > .sub-title", page) ||
      one(":scope > .third-title", page) || one(":scope > .title-block h1", page);
  }

  function continuationTitle(sourcePage) {
    const source = primarySectionTitle(sourcePage);
    const title = source ? source.cloneNode(true) : document.createElement("h2");
    if (!source) title.className = "section-title editable";
    title.classList.add("editable");
    title.dataset.continuationHeading = "true";
    const text = cleanText(title.textContent).replace(/（续）$/, "");
    title.textContent = (text || "续页") + "（续）";
    return title;
  }

  function cloneEmptyTable(sourceTable) {
    const table = sourceTable.cloneNode(true);
    const body = one("tbody", table);
    body.replaceChildren();
    table.removeAttribute("data-fact-group");
    return table;
  }

  function createContinuationPage(sourcePage, includeEmptyStructure) {
    const page = document.createElement("section");
    page.className = "page";
    page.dataset.userContinuation = "true";
    const topRule = one(":scope > .top-rule", sourcePage);
    const header = one(":scope > .page-header", sourcePage);
    const footer = pageFooter(sourcePage);
    if (topRule) page.appendChild(topRule.cloneNode(true));
    if (header) page.appendChild(header.cloneNode(true));
    const content = document.createElement("div");
    content.className = "continuation-content";
    content.appendChild(continuationTitle(sourcePage));
    if (includeEmptyStructure) {
      const body = document.createElement("p");
      body.className = "editable continuation-body";
      body.dataset.placeholder = "在此继续填写本章节内容…";
      content.appendChild(body);
      const sourceTable = one("table.report-table", sourcePage);
      if (sourceTable) content.appendChild(cloneEmptyTable(sourceTable));
    }
    page.appendChild(content);
    if (footer) page.appendChild(footer.cloneNode(true));
    sourcePage.insertAdjacentElement("afterend", page);
    return page;
  }

  function installPageControl(page) {
    if (one(":scope > [data-page-controls]", page)) return;
    const controls = document.createElement("div");
    controls.className = "page-edit-controls";
    controls.dataset.pageControls = "true";
    controls.dataset.editorUi = "true";
    const addButton = document.createElement("button");
    addButton.type = "button";
    addButton.dataset.action = "add-page";
    addButton.textContent = "＋ 添加一页";
    addButton.addEventListener("click", function () { addPageAfter(page); });
    controls.appendChild(addButton);
    if (page.dataset.userContinuation === "true") {
      const deleteButton = document.createElement("button");
      deleteButton.type = "button";
      deleteButton.className = "delete-page";
      deleteButton.dataset.action = "delete-page";
      deleteButton.textContent = "删除本页";
      deleteButton.addEventListener("click", function () { deleteContinuationPage(page); });
      controls.appendChild(deleteButton);
    }
    page.appendChild(controls);
  }

  function installPageControls() {
    all(PAGE_SELECTOR).forEach(installPageControl);
  }

  function removePageControls() {
    all("[data-page-controls]").forEach(function (controls) {
      controls.remove();
    });
  }

  function textNodeLength(node) {
    return (node.textContent || "").length;
  }

  function textFitsBoundary(element, characterCount, boundary) {
    const range = document.createRange();
    let remaining = characterCount;
    let endNode = null;
    let endOffset = 0;
    const walker = document.createTreeWalker(element, NodeFilter.SHOW_TEXT);
    let node = walker.nextNode();
    while (node) {
      if (remaining <= node.nodeValue.length) {
        endNode = node;
        endOffset = remaining;
        break;
      }
      remaining -= node.nodeValue.length;
      node = walker.nextNode();
    }
    if (!endNode) return element.getBoundingClientRect().bottom <= boundary + 1;
    range.selectNodeContents(element);
    range.setEnd(endNode, endOffset);
    const rectangles = range.getClientRects();
    const last = rectangles[rectangles.length - 1];
    return !last || last.bottom <= boundary + 1;
  }

  function splitElementAtCharacter(element, characterCount) {
    const recordElements = element.matches("[data-record-id]")
      ? [element, ...all("[data-record-id]", element)]
      : all("[data-record-id]", element);
    recordElements.forEach(function (record, index) {
      record.dataset.splitRecordKey = String(index);
    });
    const clone = element.cloneNode(true);
    const trim = function (root, keepPrefix) {
      let remaining = characterCount;
      const nodes = [];
      const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
      let node = walker.nextNode();
      while (node) {
        nodes.push(node);
        node = walker.nextNode();
      }
      nodes.forEach(function (textNode) {
        const length = textNode.nodeValue.length;
        if (keepPrefix) {
          if (remaining <= 0) textNode.nodeValue = "";
          else if (remaining < length) textNode.nodeValue = textNode.nodeValue.slice(0, remaining);
        } else {
          if (remaining >= length) textNode.nodeValue = "";
          else if (remaining > 0) textNode.nodeValue = textNode.nodeValue.slice(remaining);
        }
        remaining -= length;
      });
    };
    trim(element, true);
    trim(clone, false);
    recordElements.forEach(function (original) {
      const key = original.dataset.splitRecordKey;
      const duplicate = clone.matches('[data-split-record-key="' + key + '"]')
        ? clone
        : one('[data-split-record-key="' + key + '"]', clone);
      if (duplicate) {
        if (cleanText(original.textContent)) duplicate.removeAttribute("data-record-id");
        else original.removeAttribute("data-record-id");
        duplicate.removeAttribute("data-split-record-key");
      }
      original.removeAttribute("data-split-record-key");
    });
    [element, clone].forEach(function (root) {
      all("*", root).reverse().forEach(function (child) {
        if (!child.textContent && !child.matches("br, img, svg")) child.remove();
      });
    });
    return clone;
  }

  function splitTextElement(element, boundary) {
    const length = textNodeLength(element);
    if (length < 2) return null;
    let low = 1;
    let high = length - 1;
    let best = 0;
    while (low <= high) {
      const middle = Math.floor((low + high) / 2);
      if (textFitsBoundary(element, middle, boundary)) {
        best = middle;
        low = middle + 1;
      } else {
        high = middle - 1;
      }
    }
    if (!best || best >= length) return null;
    return splitElementAtCharacter(element, best);
  }

  function tableShell(table) {
    if (!table.dataset.factGroup) table.dataset.factGroup = "fact-group-" + (++state.factGroupCounter);
    const clone = table.cloneNode(false);
    const colgroup = one(":scope > colgroup", table);
    const head = one(":scope > thead", table);
    if (colgroup) clone.appendChild(colgroup.cloneNode(true));
    if (head) clone.appendChild(head.cloneNode(true));
    clone.appendChild(document.createElement("tbody"));
    if (table.dataset.factGroup) clone.dataset.factGroup = table.dataset.factGroup;
    return clone;
  }

  function splitOverflowingTable(table, boundary) {
    const rows = factRows(table);
    const overflowIndex = rows.findIndex(function (row) {
      return row.getBoundingClientRect().bottom > boundary + 1;
    });
    if (overflowIndex < 0) return null;
    const overflowRows = rows.slice(overflowIndex);
    const shell = tableShell(table);
    const body = one("tbody", shell);
    overflowRows.forEach(function (row) { body.appendChild(row); });
    return shell;
  }

  function isIndivisiblePageContent(element) {
    return element.matches(INDIVISIBLE_PAGE_CONTENT) || Boolean(element.querySelector("svg, img, table"));
  }

  function migrateOverflow(sourcePage, continuationPage) {
    const boundary = pageBoundary(sourcePage);
    const target = one(":scope > .continuation-content", continuationPage);
    const continuationHeadingNode = one(":scope > [data-continuation-heading]", target);
    const nodes = pageContentNodes(sourcePage);
    let crossing = nodes.findIndex(function (node) {
      return node.getBoundingClientRect().bottom > boundary + 1;
    });
    if (crossing < 0) return false;
    const moved = [];
    const crossingNode = nodes[crossing];
    const rect = crossingNode.getBoundingClientRect();
    if (rect.top < boundary && rect.bottom > boundary) {
      if (crossingNode.matches("table.report-table")) {
        const splitTable = splitOverflowingTable(crossingNode, boundary);
        if (!splitTable) return null;
        moved.push(splitTable);
      } else if (!isIndivisiblePageContent(crossingNode)) {
        const remainder = splitTextElement(crossingNode, boundary);
        if (remainder) moved.push(remainder);
        else moved.push(crossingNode);
      } else {
        moved.push(crossingNode);
      }
    } else {
      moved.push(crossingNode);
    }
    nodes.slice(crossing + 1).forEach(function (node) { moved.push(node); });
    const uniqueMoved = moved.filter(function (node, index) { return moved.indexOf(node) === index; });
    uniqueMoved.forEach(function (node) { target.appendChild(node); });
    if (continuationHeadingNode && uniqueMoved.some(function (node) { return node.matches && node.matches(".section-title"); })) {
      continuationHeadingNode.remove();
    }
    return true;
  }

  function normalizeAllFactGroups() {
    const grouped = new Map();
    all("table.report-table").filter(isFactTable).forEach(function (table) {
      const key = table.dataset.factGroup || ("fact-group-" + (++state.factGroupCounter));
      table.dataset.factGroup = key;
      if (!grouped.has(key)) grouped.set(key, []);
      grouped.get(key).push(table);
    });
    grouped.forEach(function (tables) {
      const capacities = tables.map(function (table) { return factRows(table).length; });
      const rows = tables.flatMap(function (table) { return factRows(table); });
      rows.sort(function (left, right) {
        const leftValue = cleanText(all("td", left)[1].textContent);
        const rightValue = cleanText(all("td", right)[1].textContent);
        const leftKey = leftValue && leftValue !== "—" ? leftValue : "9999-99-99";
        const rightKey = rightValue && rightValue !== "—" ? rightValue : "9999-99-99";
        return leftKey.localeCompare(rightKey);
      });
      let rowIndex = 0;
      tables.forEach(function (table) {
        const body = one("tbody", table);
        all("tbody tr", table).forEach(function (row) { row.remove(); });
        const count = capacities[tables.indexOf(table)];
        rows.slice(rowIndex, rowIndex + count).forEach(function (row) { body.appendChild(row); });
        rowIndex += count;
      });
      rows.forEach(function (row, index) {
        all("td", row)[0].textContent = String(index + 1);
      });
    });
  }

  function addPageAfter(page) {
    const beforeRecords = recordIds(document);
    const sourceSnapshot = page.cloneNode(true);
    all("[data-editor-ui]", sourceSnapshot).forEach(function (node) { node.remove(); });
    removeTableControls();
    const overflowing = pageIsOverflowing(page);
    const continuation = createContinuationPage(page, !overflowing);
    try {
      if (overflowing) {
        const migrated = migrateOverflow(page, continuation);
        if (migrated === null) throw new Error("无法确定安全拆分位置");
      }
      if (pageIsOverflowing(continuation)) {
        const availableHeight = pageBoundary(continuation) - continuation.getBoundingClientRect().top;
        const oversizedBlock = pageContentNodes(continuation).some(function (node) {
          return isIndivisiblePageContent(node) && node.getBoundingClientRect().height > availableHeight;
        });
        const oversizedRow = all("table.report-table tbody tr", continuation).some(function (row) {
          return row.getBoundingClientRect().height > availableHeight;
        });
        if (oversizedBlock || oversizedRow) {
          throw new Error("单个内容块超过一整页");
        }
      }
      installPageControl(continuation);
      installTableControls();
      editableElements().forEach(function (element) {
        element.setAttribute("contenteditable", "true");
        element.setAttribute("spellcheck", "true");
      });
      normalizeFactTables(false);
      normalizeAllFactGroups();
      renumberPages();
      const afterRecords = recordIds(document);
      if (!sameRecordIds(beforeRecords, afterRecords) || !recordIdsAreUnique(document)) {
        throw new Error("分页后事实记录重复或丢失");
      }
      markDirty();
      showToast(overflowing ? "已新增续页并迁移溢出内容。" : "已新增同章节空白续页。", "success");
      continuation.scrollIntoView({ behavior: "smooth", block: "start" });
    } catch (error) {
      continuation.remove();
      const restored = sourceSnapshot;
      page.replaceWith(restored);
      installPageControl(restored);
      installTableControls();
      renumberPages();
      showToast("添加页面失败：" + error.message + "。当前页已恢复。", "error");
    }
  }

  function deleteContinuationPage(page) {
    if (page.dataset.userContinuation !== "true") return;
    if (!window.confirm("确认删除本页及其中全部内容？")) return;
    page.remove();
    normalizeFactTables(false);
    normalizeAllFactGroups();
    renumberPages();
    markDirty();
    showToast("续页已删除，页码已重新排列。", "info");
  }

  function setEditing(enabled) {
    if (!enabled && !normalizeFactTables(true)) return false;
    state.editing = enabled;
    document.body.classList.toggle("editing-mode", enabled);
    editableElements().forEach(function (element) {
      element.setAttribute("contenteditable", enabled ? "true" : "false");
      element.setAttribute("spellcheck", enabled ? "true" : "false");
    });
    const button = one("[data-action='toggle-edit']");
    if (button) {
      button.textContent = enabled ? "完成修改" : "在线修改";
      button.setAttribute("aria-pressed", enabled ? "true" : "false");
    }
    if (enabled) {
      installTableControls();
      installPageControls();
      showToast("已进入编辑模式。双击来源单元格可修改原文链接。", "info");
    } else {
      removeTableControls();
      removePageControls();
      renumberPages();
      showToast("修改仅在当前页面有效，请及时导出所需格式。", "warning");
    }
    return true;
  }

  function toggleEdit() {
    setEditing(!state.editing);
  }

  function openLinkEditor(cell) {
    const dialog = one("#reportLinkEditor");
    if (!dialog) return;
    const link = one("a", cell);
    one("[name='link_label']", dialog).value = cleanText(link ? link.textContent : cell.textContent.replace("—", ""));
    one("[name='link_url']", dialog).value = link ? link.getAttribute("href") || "" : "";
    dialog._targetCell = cell;
    if (typeof dialog.showModal === "function") dialog.showModal();
    else dialog.setAttribute("open", "open");
  }

  function closeLinkEditor() {
    const dialog = one("#reportLinkEditor");
    if (!dialog) return;
    dialog._targetCell = null;
    if (typeof dialog.close === "function") dialog.close();
    else dialog.removeAttribute("open");
  }

  function saveLinkEditor() {
    const dialog = one("#reportLinkEditor");
    const cell = dialog && dialog._targetCell;
    if (!cell) return;
    const label = cleanText(one("[name='link_label']", dialog).value) || "来源";
    const url = cleanText(one("[name='link_url']", dialog).value);
    if (!/^https?:\/\/[^\s]+$/i.test(url)) {
      showToast("来源链接必须以 http:// 或 https:// 开头。", "error");
      one("[name='link_url']", dialog).focus();
      return;
    }
    const link = document.createElement("a");
    link.href = url;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.textContent = label;
    cell.replaceChildren(link);
    markDirty();
    closeLinkEditor();
    showToast("来源链接已更新。", "info");
  }

  function insertPlainText(text) {
    const selection = window.getSelection();
    if (!selection || !selection.rangeCount) return;
    selection.deleteFromDocument();
    const node = document.createTextNode(text);
    const range = selection.getRangeAt(0);
    range.insertNode(node);
    range.setStartAfter(node);
    range.collapse(true);
    selection.removeAllRanges();
    selection.addRange(range);
  }

  function validateLinks(root) {
    const invalid = all("a[href]", root).filter(function (link) {
      return !/^https?:\/\/[^\s]+$/i.test(link.getAttribute("href") || "");
    });
    if (invalid.length) {
      showToast("存在无效来源链接，请在导出前修正。", "error");
      return false;
    }
    return true;
  }

  function prepareForExport() {
    if (!normalizeFactTables(true)) return null;
    normalizeAllFactGroups();
    renumberPages();
    if (!recordIdsAreUnique(document)) {
      showToast("分页后存在重复事实记录，请删除异常续页后再导出。", "error");
      return null;
    }
    if (!validateLinks(document)) return null;
    const snapshot = document.createElement("div");
    all("section.page").forEach(function (page) {
      snapshot.appendChild(page.cloneNode(true));
    });
    all("[data-editor-ui], script, iframe, object, embed, form, input, button, dialog", snapshot).forEach(function (node) {
      node.remove();
    });
    all("*", snapshot).forEach(function (element) {
      element.removeAttribute("contenteditable");
      element.removeAttribute("spellcheck");
      element.classList.remove("row-selected", "validation-error");
      Array.from(element.attributes).forEach(function (attribute) {
        if (/^on/i.test(attribute.name)) element.removeAttribute(attribute.name);
      });
    });
    return snapshot;
  }

  function escapeMarkdown(value) {
    return cleanText(value).replace(/([\\`*_{}\[\]()#+.!>~-])/g, "\\$1");
  }

  function inlineMarkdown(node) {
    if (node.nodeType === Node.TEXT_NODE) return node.nodeValue || "";
    if (node.nodeType !== Node.ELEMENT_NODE) return "";
    const tag = node.tagName.toLowerCase();
    if (tag === "br") return "<br>";
    const content = Array.from(node.childNodes).map(inlineMarkdown).join("");
    if (tag === "a") {
      const href = node.getAttribute("href") || "";
      return "[" + escapeMarkdown(content) + "](" + href.replace(/\)/g, "%29") + ")";
    }
    if (tag === "strong" || tag === "b" || node.classList.contains("lead") || node.classList.contains("appendix-label")) {
      return "**" + cleanText(content) + "**";
    }
    if (tag === "em" || tag === "i") return "*" + cleanText(content) + "*";
    return content;
  }

  function markdownCell(cell) {
    return cleanText(Array.from(cell.childNodes).map(inlineMarkdown).join(""))
      .replace(/\|/g, "\\|")
      .replace(/\r?\n/g, "<br>");
  }

  function tableMarkdown(table) {
    const headerCells = all("thead th", table);
    if (!headerCells.length) return "";
    const headers = headerCells.map(markdownCell);
    const separator = headers.map(function () { return "---"; });
    const rows = all("tbody tr", table).map(function (row) {
      return all("td", row).map(markdownCell);
    });
    return [headers, separator].concat(rows).map(function (cells) {
      return "| " + cells.join(" | ") + " |";
    }).join("\n") + "\n\n";
  }

  function blockMarkdown(node) {
    if (node.nodeType === Node.TEXT_NODE) return "";
    if (node.nodeType !== Node.ELEMENT_NODE) return "";
    if (node.matches(".page-header, .page-footer, .top-rule, .toc, [data-editor-ui]")) return "";
    if (node.dataset.continuationHeading === "true") return "";
    if (node.classList.contains("continuation-body") && !cleanText(node.textContent)) return "";
    const tag = node.tagName.toLowerCase();
    const inline = function () { return cleanText(Array.from(node.childNodes).map(inlineMarkdown).join("")); };
    if (/^h[1-4]$/.test(tag)) return "#".repeat(Number(tag.slice(1))) + " " + inline() + "\n\n";
    if (tag === "p") return inline() + "\n\n";
    if (tag === "table") return tableMarkdown(node);
    if (tag === "svg") return "> 图表：" + escapeMarkdown(node.getAttribute("aria-label") || "报告图表") + "\n\n";
    if (tag === "ul" || tag === "ol") {
      return all(":scope > li", node).map(function (item, index) {
        const prefix = tag === "ol" ? String(index + 1) + ". " : "- ";
        return prefix + cleanText(Array.from(item.childNodes).map(inlineMarkdown).join(""));
      }).join("\n") + "\n\n";
    }
    if (node.classList.contains("metric")) {
      const label = cleanText((one(".label", node) || {}).textContent);
      const value = cleanText((one(".value", node) || {}).textContent);
      return "- **" + escapeMarkdown(label) + "**：" + escapeMarkdown(value) + "\n";
    }
    if (node.classList.contains("gradient-label")) return "## " + inline() + "\n\n";
    if (node.classList.contains("policy-box") || node.classList.contains("note")) return "> " + inline() + "\n\n";
    if (node.matches(".subtitle, .period, .chart-source, .card-body, .author-row")) return inline() + "\n\n";
    return Array.from(node.childNodes).map(blockMarkdown).join("");
  }

  function snapshotMarkdown(snapshot) {
    const pages = all(":scope > section.page", snapshot);
    return pages.filter(function (_, index) { return index !== 1; })
      .map(blockMarkdown)
      .join("\n")
      .replace(/\n{3,}/g, "\n\n")
      .trim() + "\n";
  }

  function downloadBlob(blob, filename) {
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    link.remove();
    window.setTimeout(function () { URL.revokeObjectURL(url); }, 1500);
  }

  function exportMarkdown() {
    const revision = state.revision;
    const snapshot = prepareForExport();
    if (!snapshot) return;
    try {
      const markdown = snapshotMarkdown(snapshot);
      downloadBlob(new Blob([markdown], { type: "text/markdown;charset=utf-8" }), exportFilename("md"));
      markExported(revision);
      showToast("Markdown 已导出。", "success");
    } catch (error) {
      console.error(error);
      showToast("Markdown 导出失败，请重新打开报告后再试。", "error");
    }
  }

  function wordInlineRuns(element, api, inherited) {
    const options = inherited || {};
    const runs = [];
    Array.from(element.childNodes).forEach(function (node) {
      if (node.nodeType === Node.TEXT_NODE) {
        const text = node.nodeValue || "";
        if (text) runs.push(new api.TextRun({ text: text, bold: options.bold, italics: options.italics, color: options.color }));
        return;
      }
      if (node.nodeType !== Node.ELEMENT_NODE) return;
      const tag = node.tagName.toLowerCase();
      if (tag === "br") {
        runs.push(new api.TextRun({ break: 1 }));
        return;
      }
      const next = {
        bold: options.bold || tag === "strong" || tag === "b" || node.classList.contains("lead") || node.classList.contains("appendix-label"),
        italics: options.italics || tag === "em" || tag === "i",
        color: node.classList.contains("highlight") ? "C83F20" : options.color,
      };
      if (tag === "a") {
        const href = node.getAttribute("href") || "";
        if (/^https?:\/\//i.test(href)) {
          const children = wordInlineRuns(node, api, { color: "0563C1" });
          runs.push(new api.ExternalHyperlink({ link: href, children: children.length ? children : [new api.TextRun({ text: href, color: "0563C1", underline: {} })] }));
        }
        return;
      }
      runs.push.apply(runs, wordInlineRuns(node, api, next));
    });
    return runs;
  }

  function wordParagraph(element, api, options) {
    const settings = options || {};
    return new api.Paragraph({
      children: wordInlineRuns(element, api),
      heading: settings.heading,
      alignment: settings.alignment,
      spacing: settings.spacing || { after: 120, line: 320 },
      pageBreakBefore: Boolean(settings.pageBreakBefore),
    });
  }

  function wordTable(table, api) {
    const rows = [];
    all("tr", table).forEach(function (row, rowIndex) {
      const cells = all(":scope > th, :scope > td", row).map(function (cell) {
        return new api.TableCell({
          columnSpan: Number(cell.getAttribute("colspan") || 1),
          shading: rowIndex === 0 ? { fill: "F8F6F4", type: api.ShadingType.CLEAR, color: "auto" } : undefined,
          margins: { top: 70, bottom: 70, left: 70, right: 70 },
          verticalAlign: api.VerticalAlign.CENTER,
          children: [new api.Paragraph({
            children: wordInlineRuns(cell, api),
            alignment: cell.classList.contains("center") || rowIndex === 0 ? api.AlignmentType.CENTER : api.AlignmentType.LEFT,
            spacing: { after: 0, line: 250 },
          })],
        });
      });
      rows.push(new api.TableRow({ children: cells, cantSplit: true }));
    });
    return new api.Table({
      rows: rows,
      width: { size: 100, type: api.WidthType.PERCENTAGE },
      layout: api.TableLayoutType.FIXED,
    });
  }

  async function svgImageRun(svg, api) {
    try {
      const clone = svg.cloneNode(true);
      clone.setAttribute("xmlns", "http://www.w3.org/2000/svg");
      const viewBox = (clone.getAttribute("viewBox") || "0 0 780 280").split(/\s+/).map(Number);
      const sourceWidth = viewBox[2] || 780;
      const sourceHeight = viewBox[3] || 280;
      const targetWidth = Math.min(sourceWidth, 900);
      const targetHeight = Math.round(targetWidth * sourceHeight / sourceWidth);
      const blob = new Blob([new XMLSerializer().serializeToString(clone)], { type: "image/svg+xml;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const image = new Image();
      const loaded = new Promise(function (resolve, reject) {
        image.onload = resolve;
        image.onerror = reject;
      });
      image.src = url;
      await loaded;
      const canvas = document.createElement("canvas");
      canvas.width = targetWidth;
      canvas.height = targetHeight;
      const context = canvas.getContext("2d");
      context.fillStyle = "#ffffff";
      context.fillRect(0, 0, targetWidth, targetHeight);
      context.drawImage(image, 0, 0, targetWidth, targetHeight);
      URL.revokeObjectURL(url);
      const pngBlob = await new Promise(function (resolve) { canvas.toBlob(resolve, "image/png", 1); });
      const data = new Uint8Array(await pngBlob.arrayBuffer());
      return new api.Paragraph({
        alignment: api.AlignmentType.CENTER,
        children: [new api.ImageRun({ type: "png", data: data, transformation: { width: 600, height: Math.round(600 * sourceHeight / sourceWidth) } })],
      });
    } catch (error) {
      return new api.Paragraph({
        children: [new api.TextRun({ text: "[图表：" + (svg.getAttribute("aria-label") || "报告图表") + "]", italics: true, color: "6B6B6B" })],
      });
    }
  }

  async function wordBlocks(node, api) {
    if (node.nodeType !== Node.ELEMENT_NODE) return [];
    if (node.matches(".page-header, .page-footer, .top-rule, .toc, [data-editor-ui]")) return [];
    if (node.classList.contains("continuation-body") && !cleanText(node.textContent)) return [];
    const tag = node.tagName.toLowerCase();
    if (tag === "h1") return [wordParagraph(node, api, { heading: api.HeadingLevel.TITLE, alignment: api.AlignmentType.CENTER })];
    if (tag === "h2") return [wordParagraph(node, api, { heading: api.HeadingLevel.HEADING_1 })];
    if (tag === "h3") return [wordParagraph(node, api, { heading: api.HeadingLevel.HEADING_2 })];
    if (tag === "h4") return [wordParagraph(node, api, { heading: api.HeadingLevel.HEADING_3 })];
    if (tag === "p") return [wordParagraph(node, api)];
    if (tag === "table") return [wordTable(node, api)];
    if (tag === "svg") return [await svgImageRun(node, api)];
    if (tag === "ul" || tag === "ol") {
      return all(":scope > li", node).map(function (item, index) {
        const prefix = tag === "ol" ? String(index + 1) + ". " : "• ";
        return new api.Paragraph({ children: [new api.TextRun({ text: prefix })].concat(wordInlineRuns(item, api)), indent: { left: 360 }, spacing: { after: 80, line: 300 } });
      });
    }
    if (node.classList.contains("metric")) {
      return [new api.Paragraph({ children: [
        new api.TextRun({ text: cleanText((one(".label", node) || {}).textContent) + "：", bold: true }),
        new api.TextRun({ text: cleanText((one(".value", node) || {}).textContent), color: "C83F20", bold: true }),
      ] })];
    }
    if (node.classList.contains("gradient-label")) {
      return [new api.Paragraph({ children: [new api.TextRun({ text: cleanText(node.textContent), bold: true, color: "C83F20", size: 28 })], spacing: { before: 160, after: 100 } })];
    }
    if (node.classList.contains("policy-box") || node.classList.contains("note")) {
      return [new api.Paragraph({ children: wordInlineRuns(node, api), shading: { fill: "F8F6F4" }, spacing: { before: 80, after: 120, line: 300 } })];
    }
    if (node.matches(".subtitle, .period, .chart-source, .card-body, .author-row")) {
      return [wordParagraph(node, api, { alignment: node.classList.contains("subtitle") || node.classList.contains("period") ? api.AlignmentType.CENTER : undefined })];
    }
    const children = [];
    for (const child of Array.from(node.children)) {
      children.push.apply(children, await wordBlocks(child, api));
    }
    return children;
  }

  async function exportWord() {
    const revision = state.revision;
    const snapshot = prepareForExport();
    if (!snapshot) return;
    if (!window.docx || !window.docx.Document || !window.docx.Packer) {
      showToast("Word 导出组件未加载，请重新生成或重新打开报告。", "error");
      return;
    }
    const button = one("[data-action='export-word']");
    if (button) button.disabled = true;
    showToast("正在生成 Word，请稍候…", "info");
    try {
      const api = window.docx;
      const children = [];
      const pages = all(":scope > section.page", snapshot);
      for (let index = 0; index < pages.length; index += 1) {
        if (index > 0) children.push(new api.Paragraph({ children: [new api.PageBreak()] }));
        children.push.apply(children, await wordBlocks(pages[index], api));
      }
      const header = new api.Header({ children: [new api.Paragraph({
        border: { bottom: { color: "C83F20", style: api.BorderStyle.SINGLE, size: 6 } },
        children: [new api.TextRun({ text: "光大医疗及相关业务基金部", bold: true, color: "C83F20" })],
      })] });
      const footer = new api.Footer({ children: [new api.Paragraph({
        alignment: api.AlignmentType.CENTER,
        children: [new api.TextRun({ text: "行业研究定期报告  ·  " }), new api.TextRun({ children: [api.PageNumber.CURRENT] })],
      })] });
      const documentFile = new api.Document({
        creator: "光大医疗及相关业务基金部",
        title: cleanText((one(".title-block h1", snapshot) || {}).textContent) || document.title,
        description: "医疗健康行业月报",
        styles: {
          default: {
            document: { run: { font: "宋体", size: 21, color: "171717" }, paragraph: { spacing: { after: 120, line: 320 } } },
            heading1: { run: { font: "微软雅黑", color: "C83F20", bold: true } },
            heading2: { run: { font: "微软雅黑", color: "C83F20", bold: true } },
            heading3: { run: { font: "微软雅黑", color: "171717", bold: true } },
          },
        },
        sections: [{
          properties: {
            page: {
              size: { width: 11906, height: 16838, orientation: api.PageOrientation.PORTRAIT },
              margin: { top: 1134, right: 1134, bottom: 1134, left: 1134, header: 540, footer: 540 },
            },
          },
          headers: { default: header },
          footers: { default: footer },
          children: children,
        }],
      });
      const blob = await api.Packer.toBlob(documentFile);
      downloadBlob(blob, exportFilename("docx"));
      markExported(revision);
      showToast("Word 已导出。", "success");
    } catch (error) {
      console.error(error);
      showToast("Word 导出失败，未生成伪文件。请重新打开报告后再试。", "error");
    } finally {
      if (button) button.disabled = false;
    }
  }

  function exportPdf() {
    const revision = state.revision;
    if (!prepareForExport()) return;
    const originalTitle = document.title;
    document.title = reportMonth() + "-healthcare-monthly-report";
    const restore = function () {
      document.title = originalTitle;
      window.removeEventListener("afterprint", restore);
      markExported(revision);
    };
    window.addEventListener("afterprint", restore);
    try {
      window.print();
      window.setTimeout(function () {
        if (document.title !== originalTitle) restore();
      }, 2000);
    } catch (error) {
      restore();
      showToast("无法打开打印窗口，请使用浏览器菜单中的打印功能。", "error");
    }
  }

  function init() {
    ensureOriginalPageMarkers();
    renumberPages();
    const actions = {
      "toggle-edit": toggleEdit,
      "export-markdown": exportMarkdown,
      "export-word": exportWord,
      "export-pdf": exportPdf,
      "save-link": saveLinkEditor,
      "cancel-link": closeLinkEditor,
    };
    Object.keys(actions).forEach(function (action) {
      const element = one("[data-action='" + action + "']");
      if (element) element.addEventListener("click", actions[action]);
    });
    document.addEventListener("input", function (event) {
      if (state.editing && event.target.closest("[contenteditable='true']")) markDirty();
    });
    document.addEventListener("paste", function (event) {
      if (!state.editing || !event.target.closest("[contenteditable='true']")) return;
      event.preventDefault();
      insertPlainText(event.clipboardData.getData("text/plain"));
      markDirty();
    });
    document.addEventListener("click", function (event) {
      const link = event.target.closest("a");
      if (state.editing && link) {
        event.preventDefault();
        showToast("双击来源单元格可修改链接。", "info");
      }
      const row = event.target.closest("table.report-table tbody tr");
      if (state.editing && row && isFactTable(row.closest("table")) && all("td", row).length > 1) selectRow(row);
    });
    document.addEventListener("dblclick", function (event) {
      if (!state.editing) return;
      const cell = event.target.closest("table.report-table td:last-child");
      if (!cell) return;
      const table = cell.closest("table");
      if (tableHeaders(table).slice(-1)[0] !== "来源") return;
      event.preventDefault();
      openLinkEditor(cell);
    });
    window.addEventListener("beforeunload", function (event) {
      if (!state.dirty) return;
      event.preventDefault();
      event.returnValue = "";
    });
    window.MonthlyReportUI = {
      state: state,
      toggleEdit: toggleEdit,
      exportMarkdown: exportMarkdown,
      exportWord: exportWord,
      exportPdf: exportPdf,
      snapshotMarkdown: snapshotMarkdown,
      prepareForExport: prepareForExport,
      addPageAfter: addPageAfter,
      deleteContinuationPage: deleteContinuationPage,
      renumberPages: renumberPages,
      pageIsOverflowing: pageIsOverflowing,
    };
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
}());
