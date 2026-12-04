/* ==========================================================================
   Smart voucher entry
   --------------------------------------------------------------------------
   Turns the bare double-entry grid on the New Voucher page into something a
   non-accountant can use:
     * "What happened?" templates that fill the debit / credit accounts
     * a goods picker (item, qty, rate, discount) that writes a real line
     * auto-balance for the remaining amount
     * amount in words, and Enter-to-add-next-line
   It never changes the POST contract: the same
   account_id_N / debit_N / credit_N / description_N inputs are used.
   ========================================================================== */
(function () {
  "use strict";

  var form = document.getElementById("journal-form");
  var table = document.getElementById("line-table");
  if (!form || !table) return;

  var entryType = document.getElementById("entry_type");
  var descInput = document.getElementById("description");

  function num(value) {
    var n = parseFloat((value || "").toString().replace(/[,\s]/g, ""));
    return isNaN(n) ? 0 : n;
  }
  function money(n) {
    return "Rs. " + (Math.round(n * 100) / 100).toLocaleString(undefined, {
      minimumFractionDigits: 2, maximumFractionDigits: 2
    });
  }
  function fire(el) {
    el.dispatchEvent(new Event("input", { bubbles: true }));
    el.dispatchEvent(new Event("change", { bubbles: true }));
  }

  function rows() {
    return Array.prototype.slice.call(table.querySelectorAll("[data-line]"));
  }
  function parts(row) {
    return {
      row: row,
      account: row.querySelector("select"),
      debit: row.querySelector('[data-field="debit"]'),
      credit: row.querySelector('[data-field="credit"]'),
      desc: row.querySelector('input[name^="description_"]')
    };
  }
  function isEmpty(p) {
    return !p.account.value && !num(p.debit.value) && !num(p.credit.value);
  }
  function isBlank(p) {
    return isEmpty(p) && !(p.desc && p.desc.value.trim());
  }
  function cleanRow(row) {
    row.classList.remove("is-filled", "flash");
  }
  function flash(row) {
    cleanRow(row);
    row.classList.add("is-filled");
    void row.offsetWidth;
    row.classList.add("flash");
    setTimeout(function () { row.classList.remove("flash"); }, 1000);
  }

  function addLine() {
    var btn = document.getElementById("add-line");
    if (btn) btn.click();
    var all = rows();
    var last = all[all.length - 1];
    if (last) cleanRow(last);
    return last ? parts(last) : null;
  }
  function emptyLine(reuseFull) {
    var found = rows().map(parts).filter(reuseFull ? isEmpty : isBlank)[0];
    return found || addLine();
  }
  /* a row that already carries this account but has no amount yet (best place
     to write the goods line — keeps a simple sale to two lines) */
  function rowForAccount(accountId, side) {
    if (!accountId) return null;
    var found = null;
    rows().forEach(function (r) {
      var p = parts(r);
      if (found || p.account.value !== accountId) return;
      if (num(p.debit.value) || num(p.credit.value)) return;
      found = p;
    });
    return found;
  }
  /* a row that already has an account but no amount — the natural partner line */
  function rowWithAccountNoAmount(accountId) {
    var found = null;
    rows().forEach(function (r) {
      var p = parts(r);
      if (found || !p.account.value) return;
      if (accountId && p.account.value === accountId) return;
      if (num(p.debit.value) || num(p.credit.value)) return;
      found = p;
    });
    return found;
  }

  function setSide(p, which, value) {
    if (which === "debit") {
      p.debit.value = value === "" ? "" : value;
      p.credit.value = "";
      fire(p.debit);
    } else {
      p.credit.value = value === "" ? "" : value;
      p.debit.value = "";
      fire(p.credit);
    }
  }

  /* ------------------------------------------------------------------ */
  /* 1. transaction templates                                           */
  /* ------------------------------------------------------------------ */
  var activeTemplate = null; /* {debit, credit, debitRow, creditRow} */
  var chips = Array.prototype.slice.call(document.querySelectorAll("[data-template]"));
  var activeBar = document.getElementById("qs-active");
  var activeLabel = document.getElementById("qs-active-label");
  var expenseBox = document.getElementById("qs-expense");
  var expenseSelect = document.getElementById("qs-expense-select");

  function totals() {
    var debit = 0, credit = 0;
    rows().forEach(function (r) {
      var p = parts(r);
      debit += num(p.debit.value);
      credit += num(p.credit.value);
    });
    return { debit: debit, credit: credit };
  }

  function setActive(chip) {
    chips.forEach(function (c) { c.classList.toggle("is-active", c === chip); });
  }

  function describeActive(chipLabel, debitLabel, creditLabel) {
    if (!activeLabel) return;
    activeLabel.innerHTML = '<strong>' + chipLabel + "</strong> &mdash; Dr " + debitLabel +
      " &nbsp;/&nbsp; Cr " + creditLabel + ". Now type the amount.";
    if (activeBar) activeBar.classList.remove("d-none");
  }

  function applyTemplate(chip) {
    var t = totals();
    if (t.debit > 0 || t.credit > 0) {
      if (!window.confirm("This will replace the accounts on the first two lines. Continue?")) {
        return;
      }
    }
    var all = rows();
    var first = parts(all[0]);
    var second = parts(all[1] || all[0]);
    if (!all[1]) second = addLine();

    /* reset every line the template is about to re-point */
    [first, second].forEach(function (p) {
      if (p.desc) p.desc.value = "";
      p.debit.value = "";
      p.credit.value = "";
    });

    first.account.value = chip.dataset.debit;
    second.account.value = chip.dataset.credit;
    if (entryType) entryType.value = chip.dataset.type;
    if (descInput && (!descInput.value.trim() || descInput.dataset.template === "1")) {
      descInput.value = chip.dataset.desc;
      descInput.dataset.template = "1";
    }
    fire(first.account);
    fire(second.account);

    activeTemplate = {
      debit: chip.dataset.debit,
      credit: chip.dataset.credit,
      debitRow: first,
      creditRow: second
    };

    /* keep the goods picker on the same side: selling -> Sales,
       buying -> Purchases, so items land in the right account */
    var goodsBar = document.getElementById("goods-bar");
    var goodsSide = document.getElementById("goods-side");
    if (goodsBar && goodsSide) {
      var salesId = goodsBar.dataset.sales;
      var purchId = goodsBar.dataset.purchases;
      if (salesId && chip.dataset.credit === salesId) {
        goodsSide.value = "credit";
      } else if (purchId && chip.dataset.debit === purchId) {
        goodsSide.value = "debit";
      }
      goodsSide.dispatchEvent(new Event("change", { bubbles: true }));
    }
    setActive(chip);
    describeActive(chip.dataset.key ? chip.querySelector("strong").textContent : "",
      chip.dataset.debitLabel, chip.dataset.creditLabel);

    if (chip.dataset.expensePicker === "1" && expenseBox) {
      expenseBox.classList.remove("d-none");
    } else if (expenseBox) {
      expenseBox.classList.add("d-none");
    }

    flash(first.row);
    if (first.debit) first.debit.focus();
  }

  chips.forEach(function (chip) {
    chip.addEventListener("click", function () { applyTemplate(chip); });
  });

  if (expenseSelect) {
    expenseSelect.addEventListener("change", function () {
      var opt = expenseSelect.selectedOptions[0];
      if (!activeTemplate || !opt) return;
      activeTemplate.debitRow.account.value = opt.value;
      activeTemplate.debit = opt.value;
      fire(activeTemplate.debitRow.account);
      var active = chips.filter(function (c) { return c.classList.contains("is-active"); })[0];
      describeActive(active ? active.querySelector("strong").textContent : "Expense",
        opt.dataset.label, activeTemplate.creditRow.account.selectedOptions[0].textContent.trim());
    });
  }

  var clearBtn = document.getElementById("qs-clear");
  if (clearBtn) {
    clearBtn.addEventListener("click", function () {
      rows().forEach(function (r) {
        var p = parts(r);
        p.account.value = "";
        p.debit.value = "";
        p.credit.value = "";
        if (p.desc) p.desc.value = "";
        cleanRow(r);
      });
      if (descInput) { descInput.value = ""; delete descInput.dataset.template; }
      chips.forEach(function (c) { c.classList.remove("is-active"); });
      if (activeBar) activeBar.classList.add("d-none");
      if (expenseBox) expenseBox.classList.add("d-none");
      activeTemplate = null;
      fire(form);
      var first = parts(rows()[0]);
      if (first.account) first.account.focus();
    });
  }

  /* ------------------------------------------------------------------ */
  /* 2. goods picker                                                    */
  /* ------------------------------------------------------------------ */
  var bar = document.getElementById("goods-bar");
  if (bar) {
    var productSel = document.getElementById("goods-product");
    var qtyEl = document.getElementById("goods-qty");
    var rateEl = document.getElementById("goods-rate");
    var discEl = document.getElementById("goods-disc");
    var sideEl = document.getElementById("goods-side");
    var amountEl = document.getElementById("goods-amount");
    var addBtn = document.getElementById("goods-add");

    function goodsAmount() {
      var qty = num(qtyEl.value) || 0;
      var rate = num(rateEl.value);
      var disc = Math.min(Math.max(num(discEl.value), 0), 100);
      return Math.round(qty * rate * (1 - disc / 100) * 100) / 100;
    }
    function preview() {
      if (amountEl) amountEl.textContent = money(goodsAmount());
    }

    function fillPrice() {
      var opt = productSel.selectedOptions[0];
      if (!opt || !opt.value) { preview(); return; }
      var buying = sideEl.value === "debit";
      var price = num(buying ? opt.dataset.cost : opt.dataset.price);
      if (price > 0) rateEl.value = price.toFixed(2);
      if (opt.dataset.discount) discEl.value = opt.dataset.discount;
      preview();
    }

    productSel.addEventListener("change", fillPrice);
    sideEl.addEventListener("change", fillPrice);
    [qtyEl, rateEl, discEl].forEach(function (el) { el.addEventListener("input", preview); });
    preview();

    addBtn.addEventListener("click", function () {
      var opt = productSel.selectedOptions[0];
      if (!opt || !opt.value) {
        productSel.focus();
        productSel.classList.add("is-invalid");
        setTimeout(function () { productSel.classList.remove("is-invalid"); }, 1400);
        return;
      }
      var qty = num(qtyEl.value) || 1;
      var amount = goodsAmount();
      if (amount <= 0) {
        rateEl.focus();
        return;
      }
      var selling = sideEl.value === "credit";
      var accountId = selling ? bar.dataset.sales : bar.dataset.purchases;

      /* 1. the item's own account row if it is still empty (first item),
         2. a completely blank row,
         3. a brand-new line — one line per item after that */
      var target = rowForAccount(accountId, selling ? "credit" : "debit") ||
        emptyLine(true) || addLine();
      if (!target) return;

      if (accountId) target.account.value = accountId;
      var disc = Math.min(Math.max(num(discEl.value), 0), 100);
      var label = opt.dataset.name + " × " + qty + (disc ? " (−" + disc + "%)" : "");
      setSide(target, selling ? "credit" : "debit", amount.toFixed(2));
      if (target.desc) target.desc.value = label;

      /* keep a chosen template's other side in step so the voucher stays balanced */
      if (activeTemplate) {
        var counterId = selling ? activeTemplate.debit : activeTemplate.credit;
        var counterSide = selling ? "debit" : "credit";
        var counter = null;
        rows().forEach(function (r) {
          var p = parts(r);
          if (!counter && p.account.value === counterId && p !== target) counter = p;
        });
        if (counter) {
          var current = num(counterSide === "debit" ? counter.debit.value : counter.credit.value);
          setSide(counter, counterSide, (current + amount).toFixed(2));
          flash(counter.row);
        }
      }

      flash(target.row);
      preview();
      qtyEl.value = "1";
      if (target.debit) target[target.debit.value ? "debit" : "credit"].focus();
    });
  }

  /* ------------------------------------------------------------------ */
  /* 3. auto-balance                                                    */
  /* ------------------------------------------------------------------ */
  var autoBtn = document.getElementById("auto-balance");
  if (autoBtn) {
    autoBtn.addEventListener("click", function () {
      var t = totals();
      var diff = Math.round((t.debit - t.credit) * 100) / 100;
      var status = document.getElementById("balance-status");
      if (Math.abs(diff) < 0.005) {
        if (status) {
          status.textContent = "Already balanced";
          status.className = "status-pill ok";
          setTimeout(function () { fire(form); }, 1200);
        }
        return;
      }
      var side = diff > 0 ? "credit" : "debit";
      var amount = Math.abs(diff);
      /* prefer the template's partner line (it already has the right account),
         then any row that has an account, then a blank row, then a new line */
      var counterpartId = activeTemplate
        ? (side === "credit" ? activeTemplate.credit : activeTemplate.debit) : null;
      var target = (counterpartId ? rowForAccount(counterpartId) : null) ||
        rowWithAccountNoAmount(null) || emptyLine(true) || addLine();
      if (!target) return;
      setSide(target, side, amount.toFixed(2));
      if (target.desc && !target.desc.value) target.desc.value = "Balancing amount";
      flash(target.row);
      if (target.account) target.account.focus();
    });
  }

  /* ------------------------------------------------------------------ */
  /* 4. amount in words                                                 */
  /* ------------------------------------------------------------------ */
  var ONES = ["", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine",
    "Ten", "Eleven", "Twelve", "Thirteen", "Fourteen", "Fifteen", "Sixteen",
    "Seventeen", "Eighteen", "Nineteen"];
  var TENS = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy",
    "Eighty", "Ninety"];

  function under100(n) {
    if (n < 20) return ONES[n];
    return TENS[Math.floor(n / 10)] + (n % 10 ? " " + ONES[n % 10] : "");
  }
  function under1000(n) {
    var out = "";
    if (n >= 100) {
      out = ONES[Math.floor(n / 100)] + " Hundred";
      n = n % 100;
      if (n) out += " ";
    }
    return out + under100(n);
  }
  function inWords(value) {
    var rupees = Math.floor(value);
    var paise = Math.round((value - rupees) * 100);
    if (!rupees && !paise) return "";
    var parts = [];
    var crore = Math.floor(rupees / 10000000);
    var lakh = Math.floor((rupees % 10000000) / 100000);
    var thousand = Math.floor((rupees % 100000) / 1000);
    var rest = rupees % 1000;
    if (crore) parts.push(under1000(crore) + " Crore");
    if (lakh) parts.push(under100(lakh) + " Lakh");
    if (thousand) parts.push(under100(thousand) + " Thousand");
    if (rest) parts.push(under1000(rest));
    var words = "Rupees " + (parts.length ? parts.join(" ") : "Zero");
    if (paise) words += " and " + under100(paise) + " Paisa";
    return words + " Only";
  }

  var wordsEl = document.getElementById("amount-words");
  function renderWords() {
    if (!wordsEl) return;
    var t = totals();
    var base = Math.max(t.debit, t.credit);
    var words = inWords(base);
    wordsEl.innerHTML = words ? "In words: <strong>" + words + "</strong>" : "In words: —";
  }
  form.addEventListener("input", renderWords);
  form.addEventListener("change", renderWords);
  renderWords();

  /* ------------------------------------------------------------------ */
  /* 5. never submit a line that has an amount but no account           */
  /* ------------------------------------------------------------------ */
  var postBtn = document.getElementById("post-btn");
  function guardAccounts() {
    if (!postBtn) return;
    var missing = [];
    rows().forEach(function (r, idx) {
      var p = parts(r);
      if (!p.account.value && (num(p.debit.value) || num(p.credit.value))) {
        missing.push(idx + 1);
      }
    });
    var status = document.getElementById("balance-status");
    if (missing.length) {
      postBtn.disabled = true;
      postBtn.title = "Choose an account on line " + missing.join(", ") + " first";
      if (status && !status.dataset.locked) {
        status.className = "status-pill bad";
        status.textContent = "Choose an account on line " + missing.join(", ");
      }
    }
  }
  form.addEventListener("input", guardAccounts);
  form.addEventListener("change", guardAccounts);
  guardAccounts();

  /* ------------------------------------------------------------------ */
  /* 6. Enter on the last amount adds a new line                        */
  /* ------------------------------------------------------------------ */
  form.addEventListener("keydown", function (e) {
    if (e.key !== "Enter") return;
    var el = e.target;
    if (!el || el.tagName !== "INPUT" || !el.hasAttribute("data-field")) return;
    var all = rows();
    var row = el.closest("[data-line]");
    if (row !== all[all.length - 1]) {
      /* jump to the matching field on the next line */
      var idx = all.indexOf(row);
      var next = all[idx + 1];
      if (next) {
        e.preventDefault();
        var field = next.querySelector('[data-field="' + el.getAttribute("data-field") + '"]');
        if (field) field.focus();
      }
      return;
    }
    e.preventDefault();
    var p = addLine();
    if (p && p.account) p.account.focus();
  });
})();
