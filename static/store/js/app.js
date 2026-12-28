(function () {
  const drawer = document.getElementById('cart-drawer');
  const backdrop = document.getElementById('drawer-backdrop');
  const openDrawerBtn = document.getElementById('open-cart-drawer');
  const closeDrawerBtn = document.getElementById('close-cart-drawer');
  const drawerItemsEl = document.getElementById('drawer-items');
  const drawerSubtotalEl = document.getElementById('drawer-subtotal');
  const drawerShippingTextEl = document.getElementById('drawer-shipping-text');
  const drawerProgressEl = document.getElementById('drawer-progress');
  const navCountEl = document.getElementById('nav-cart-count');
  const toastEl = document.getElementById('store-toast');
  const csrfToken = document.querySelector('meta[name="csrf-token"]')?.content || '';

  let toastTimer = null;

  function showToast(message) {
    if (!toastEl) return;
    toastEl.textContent = message;
    toastEl.classList.add('is-visible');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => toastEl.classList.remove('is-visible'), 3000);
  }

  function openDrawer() {
    if (!drawer || !backdrop) return;
    drawer.classList.add('is-open');
    backdrop.classList.add('is-open');
    document.body.style.overflow = 'hidden';
  }

  function closeDrawer() {
    if (!drawer || !backdrop) return;
    drawer.classList.remove('is-open');
    backdrop.classList.remove('is-open');
    document.body.style.overflow = '';
  }

  function renderDrawer(cart) {
    if (navCountEl) {
      navCountEl.textContent = cart.count;
    }
    if (drawerSubtotalEl) {
      drawerSubtotalEl.textContent = `₹${cart.subtotal}`;
    }
    if (drawerProgressEl) {
      drawerProgressEl.style.width = `${cart.free_shipping_progress}%`;
    }
    if (drawerShippingTextEl) {
      if (Number(cart.amount_to_free_shipping) <= 0 && cart.count > 0) {
        drawerShippingTextEl.textContent = 'Complimentary express shipping unlocked.';
      } else {
        drawerShippingTextEl.textContent = `Add ₹${cart.amount_to_free_shipping} more for complimentary shipping.`;
      }
    }
    if (!drawerItemsEl) return;

    if (!cart.items.length) {
      drawerItemsEl.innerHTML = `
        <div style="padding: 40px 12px; text-align: center; color: var(--ink-muted);">
          <p style="margin-bottom: 16px;">Your studio bag is currently empty.</p>
          <a href="/shop/" class="btn btn-outline btn-sm">Explore Objects</a>
        </div>
      `;
      return;
    }

    drawerItemsEl.innerHTML = cart.items
      .map(
        (item) => `
      <div class="cart-row" style="grid-template-columns: 70px 1fr auto; padding: 14px 0;">
        <a href="${item.url}" class="cart-thumb" style="width: 70px; height: 78px;">
          <img src="${item.image_url}" alt="${item.name}">
        </a>
        <div>
          <a href="${item.url}" style="font-weight: 600; display: block; font-size: 14px;">${item.name}</a>
          <span style="font-size: 13px; color: var(--ink-muted);">₹${item.price}</span>
          <div style="display: flex; align-items: center; gap: 8px; margin-top: 8px;">
            <button type="button" class="drawer-qty-btn icon-btn" data-id="${item.id}" data-qty="${item.quantity - 1}" style="padding: 2px 10px;">-</button>
            <span style="font-size: 13px; font-weight: 600;">${item.quantity}</span>
            <button type="button" class="drawer-qty-btn icon-btn" data-id="${item.id}" data-qty="${item.quantity + 1}" style="padding: 2px 10px;">+</button>
          </div>
        </div>
        <div style="text-align: right;">
          <strong style="font-size: 14px; display: block;">₹${item.line_total}</strong>
          <button type="button" class="drawer-remove-btn" data-id="${item.id}" style="background: none; border: none; color: var(--ink-muted); font-size: 12px; cursor: pointer; margin-top: 6px; text-decoration: underline;">Remove</button>
        </div>
      </div>`
      )
      .join('');
  }

  async function postForm(url, formData) {
    const res = await fetch(url, {
      method: 'POST',
      headers: {
        'X-Requested-With': 'XMLHttpRequest',
        'X-CSRFToken': csrfToken,
      },
      body: formData,
    });
    return res.json();
  }

  if (openDrawerBtn) openDrawerBtn.addEventListener('click', openDrawer);
  if (closeDrawerBtn) closeDrawerBtn.addEventListener('click', closeDrawer);
  if (backdrop) backdrop.addEventListener('click', closeDrawer);

  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') closeDrawer();
  });

  // Intercept AJAX add-to-cart forms
  document.addEventListener('submit', async (e) => {
    const form = e.target.closest('form.js-cart-form');
    if (!form) return;
    e.preventDefault();
    try {
      const data = await postForm(form.action, new FormData(form));
      if (data.cart) renderDrawer(data.cart);
      if (data.ok) {
        openDrawer();
        showToast(data.message);
      } else {
        showToast(data.message || 'Could not update bag.');
      }
    } catch {
      form.submit();
    }
  });

  // Drawer quantity +/- and remove buttons
  if (drawerItemsEl) {
    drawerItemsEl.addEventListener('click', async (e) => {
      const qtyBtn = e.target.closest('.drawer-qty-btn');
      const removeBtn = e.target.closest('.drawer-remove-btn');
      if (qtyBtn) {
        const id = qtyBtn.dataset.id;
        const qty = qtyBtn.dataset.qty;
        const fd = new FormData();
        fd.append('quantity', qty);
        const data = await postForm(`/cart/update/${id}/`, fd);
        if (data.cart) renderDrawer(data.cart);
      } else if (removeBtn) {
        const id = removeBtn.dataset.id;
        const data = await postForm(`/cart/remove/${id}/`, new FormData());
        if (data.cart) renderDrawer(data.cart);
        showToast(data.message || 'Item removed.');
      }
    });
  }

  // Wishlist toggle persisted in DB/session via /wishlist/toggle/<id>/
  const navWishlistCount = document.getElementById('nav-wishlist-count');
  document.addEventListener('click', async (e) => {
    const btn = e.target.closest('.wishlist-btn');
    if (!btn) return;
    e.preventDefault();
    const id = btn.dataset.productId;
    try {
      const data = await postForm(`/wishlist/toggle/${id}/`, new FormData());
      btn.classList.toggle('is-saved', Boolean(data.saved));
      btn.innerHTML = data.saved ? '&#9829;' : '&#9825;';
      if (navWishlistCount && typeof data.count === 'number') {
        navWishlistCount.textContent = data.count;
      }
      showToast(data.message);
    } catch {
      showToast('Could not update wishlist.');
    }
  });

  // Theme toggle (Light / Dark mode)
  const themeBtn = document.getElementById('theme-toggle-btn');
  const savedTheme = localStorage.getItem('ayodhya_theme') || 'light';
  function updateThemeButtonLabel(theme) {
    if (!themeBtn) return;
    const label = theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode';
    themeBtn.setAttribute('aria-label', label);
    themeBtn.setAttribute('title', label);
  }
  document.documentElement.setAttribute('data-theme', savedTheme);
  if (themeBtn) {
    updateThemeButtonLabel(savedTheme);
    themeBtn.addEventListener('click', () => {
      const cur = document.documentElement.getAttribute('data-theme') === 'dark' ? 'dark' : 'light';
      const next = cur === 'dark' ? 'light' : 'dark';
      document.documentElement.setAttribute('data-theme', next);
      localStorage.setItem('ayodhya_theme', next);
      updateThemeButtonLabel(next);
    });
  }

  // Header Location PIN popover
  const locBtn = document.getElementById('location-pin-btn');
  const locPopover = document.getElementById('location-popover');
  if (locBtn && locPopover) {
    locBtn.addEventListener('click', (e) => {
      e.stopPropagation();
      locPopover.classList.toggle('is-open');
    });
    document.addEventListener('click', (e) => {
      if (!e.target.closest('.location-wrap')) locPopover.classList.remove('is-open');
    });
  }

  // Categories dropdown click toggle
  const catDropdown = document.getElementById('categories-dropdown');
  const catBtn = document.getElementById('categories-dropdown-btn');
  if (catDropdown && catBtn) {
    function closeCatDropdown() {
      catDropdown.classList.remove('is-open');
      catBtn.setAttribute('aria-expanded', 'false');
    }
    catBtn.addEventListener('click', (e) => {
      e.preventDefault();
      e.stopPropagation();
      const willOpen = !catDropdown.classList.contains('is-open');
      catDropdown.classList.toggle('is-open', willOpen);
      catBtn.setAttribute('aria-expanded', willOpen ? 'true' : 'false');
    });
    document.addEventListener('click', (e) => {
      if (!e.target.closest('#categories-dropdown')) closeCatDropdown();
    });
    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') closeCatDropdown();
    });
  }

  // Search Autocomplete + Recent Search History
  const searchInput = document.getElementById('header-search-input');
  const suggestBox = document.getElementById('search-suggest-box');
  let searchDebounce = null;
  if (searchInput && suggestBox) {
    async function loadSuggestions(q) {
      try {
        const res = await fetch(`/api/search-suggest/?q=${encodeURIComponent(q)}`);
        const data = await res.json();
        const blocks = [];
        if (data.products && data.products.length) {
          blocks.push('<div style="font-size:10px;text-transform:uppercase;letter-spacing:.1em;color:var(--ink-muted);padding:4px 8px;">Products</div>');
          data.products.forEach((p) => {
            blocks.push(
              `<a href="${p.url}" class="suggest-item">
                <img src="${p.image_url}" alt="${p.name}" style="width:36px;height:40px;object-fit:cover;border-radius:4px;">
                <div style="flex:1;min-width:0;">
                  <strong style="display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${p.name}</strong>
                  <span style="font-size:11px;color:var(--ink-muted);">${p.brand || p.category}</span>
                </div>
                <strong>₹${p.price}</strong>
              </a>`
            );
          });
        }
        if (data.brands && data.brands.length) {
          blocks.push('<div style="font-size:10px;text-transform:uppercase;letter-spacing:.1em;color:var(--ink-muted);padding:4px 8px;">Brands</div>');
          data.brands.forEach((b) => {
            blocks.push(`<a href="${b.url}" class="suggest-item"><strong>Brand:</strong> <span>${b.name}</span></a>`);
          });
        }
        if (!q && data.history && data.history.length) {
          blocks.push('<div style="font-size:10px;text-transform:uppercase;letter-spacing:.1em;color:var(--ink-muted);padding:4px 8px;">Recent Searches</div>');
          data.history.forEach((term) => {
            blocks.push(`<a href="/shop/?q=${encodeURIComponent(term)}" class="suggest-item">&#8635; ${term}</a>`);
          });
        }
        if (blocks.length) {
          suggestBox.innerHTML = blocks.join('');
          suggestBox.classList.add('is-open');
        } else {
          suggestBox.classList.remove('is-open');
        }
      } catch {
        suggestBox.classList.remove('is-open');
      }
    }

    searchInput.addEventListener('focus', () => loadSuggestions(searchInput.value.trim()));
    searchInput.addEventListener('input', () => {
      clearTimeout(searchDebounce);
      searchDebounce = setTimeout(() => loadSuggestions(searchInput.value.trim()), 200);
    });
    document.addEventListener('click', (e) => {
      if (!e.target.closest('.search-wrap')) suggestBox.classList.remove('is-open');
    });
  }

  // Quantity steppers on product detail page
  document.querySelectorAll('.qty-stepper').forEach((stepper) => {
    const input = stepper.querySelector('input');
    const dec = stepper.querySelector('[data-step="-1"]');
    const inc = stepper.querySelector('[data-step="1"]');
    if (!input || !dec || !inc) return;
    dec.addEventListener('click', () => {
      const val = Math.max(1, (parseInt(input.value, 10) || 1) - 1);
      input.value = val;
    });
    inc.addEventListener('click', () => {
      const max = parseInt(input.max, 10) || 99;
      const val = Math.min(max, (parseInt(input.value, 10) || 1) + 1);
      input.value = val;
    });
  });

  // Newsletter AJAX submit
  const newsletterForm = document.getElementById('footer-newsletter-form');
  if (newsletterForm) {
    newsletterForm.addEventListener('submit', async (e) => {
      e.preventDefault();
      try {
        const data = await postForm(newsletterForm.action, new FormData(newsletterForm));
        showToast(data.message);
        if (data.ok) newsletterForm.reset();
      } catch {
        newsletterForm.submit();
      }
    });
  }

  // Mobile nav toggle
  const mobileBtn = document.getElementById('mobile-nav-btn');
  const mobileDrawer = document.getElementById('mobile-nav-panel');
  if (mobileBtn && mobileDrawer) {
    mobileBtn.addEventListener('click', () => {
      const isHidden = mobileDrawer.hasAttribute('hidden');
      if (isHidden) mobileDrawer.removeAttribute('hidden');
      else mobileDrawer.setAttribute('hidden', '');
    });
  }

  // Floating AI Finder button & instant search widget
  const aiFab = document.getElementById('ai-fab-btn');
  const aiWidget = document.getElementById('ai-float-widget');
  const aiClose = document.getElementById('ai-float-close');
  const aiForm = document.getElementById('ai-float-form');
  const aiInput = document.getElementById('ai-float-input');
  const aiResults = document.getElementById('ai-float-results');

  if (aiFab && aiWidget) {
    aiFab.addEventListener('click', () => {
      aiWidget.classList.toggle('is-open');
      if (aiWidget.classList.contains('is-open') && aiInput) aiInput.focus();
    });
  }
  if (aiClose && aiWidget) {
    aiClose.addEventListener('click', () => aiWidget.classList.remove('is-open'));
  }

  async function runFloatAiQuery(queryText) {
    if (!aiResults || !queryText) return;
    aiResults.innerHTML = '<p style="font-size:12px;color:var(--ink-muted);">Searching catalog with AI...</p>';
    try {
      const res = await fetch(`/ai-finder/?prompt=${encodeURIComponent(queryText)}`, {
        headers: { 'X-Requested-With': 'XMLHttpRequest' },
      });
      const data = await res.json();
      aiResults.innerHTML = '';

      if (data.ai_summary) {
        const sumEl = document.createElement('p');
        sumEl.style.cssText = 'margin:0;font-size:11.5px;line-height:1.45;padding:8px 10px;border-radius:8px;background:var(--accent-soft);color:var(--ink-primary);border:1px solid #e2b89e;';
        sumEl.textContent = data.ai_summary;
        aiResults.appendChild(sumEl);
      }

      if (!data.results || !data.results.length) {
        const empty = document.createElement('p');
        empty.style.cssText = 'font-size:12px;color:var(--ink-muted);margin:0;';
        empty.textContent = 'No exact match found. Try "shirt", "phone", or "under 5000".';
        aiResults.appendChild(empty);
        return;
      }

      const badge = document.createElement('span');
      badge.style.cssText = 'font-size:10px;font-weight:700;letter-spacing:0.06em;text-transform:uppercase;color:var(--accent);';
      badge.textContent = data.engine === 'llm_rag' ? '✨ Gemini LLM + Catalog RAG' : 'Local Smart Match';
      aiResults.appendChild(badge);

      data.results.slice(0, 4).forEach((r) => {
        const link = document.createElement('a');
        link.href = r.url;
        link.style.cssText = 'display:flex;align-items:center;gap:10px;padding:8px;border:1px solid var(--border);border-radius:10px;background:var(--bg-page);';

        const img = document.createElement('img');
        img.src = r.image_url;
        img.alt = r.name;
        img.style.cssText = 'width:46px;height:52px;object-fit:cover;border-radius:6px;flex-shrink:0;';

        const meta = document.createElement('div');
        meta.style.cssText = 'min-width:0;flex:1;';
        const title = document.createElement('strong');
        title.style.cssText = 'display:block;font-size:13px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;';
        title.textContent = r.name;
        const reason = document.createElement('span');
        reason.style.cssText = 'display:block;font-size:11px;color:var(--ink-muted);';
        reason.textContent = r.reason;
        meta.appendChild(title);
        meta.appendChild(reason);

        const priceWrap = document.createElement('div');
        priceWrap.style.cssText = 'text-align:right;flex-shrink:0;';
        const priceEl = document.createElement('strong');
        priceEl.style.cssText = 'display:block;font-size:13px;';
        priceEl.textContent = `₹${r.price}`;
        const pctEl = document.createElement('span');
        pctEl.style.cssText = 'font-size:10px;color:var(--accent);font-weight:700;';
        pctEl.textContent = `${r.match_pct}%`;
        priceWrap.appendChild(priceEl);
        priceWrap.appendChild(pctEl);

        link.appendChild(img);
        link.appendChild(meta);
        link.appendChild(priceWrap);
        aiResults.appendChild(link);
      });
    } catch {
      aiResults.innerHTML = '<p style="font-size:12px;color:#b91c1c;">Could not fetch AI results right now.</p>';
    }
  }

  if (aiForm && aiInput) {
    aiForm.addEventListener('submit', (e) => {
      e.preventDefault();
      runFloatAiQuery(aiInput.value.trim());
    });
  }

  document.querySelectorAll('.js-float-chip').forEach((chip) => {
    chip.addEventListener('click', () => {
      if (aiInput) aiInput.value = chip.dataset.q;
      runFloatAiQuery(chip.dataset.q);
    });
  });

  // Live Limited Period Offer countdown timers
  document.querySelectorAll('[data-countdown-seconds]').forEach((el) => {
    let secs = parseInt(el.dataset.countdownSeconds, 10) || 0;
    function fmt() {
      const h = Math.floor(secs / 3600);
      const m = Math.floor((secs % 3600) / 60);
      const s = secs % 60;
      el.textContent = `${String(h).padStart(2, '0')}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
    }
    fmt();
    if (secs > 0) {
      setInterval(() => {
        if (secs > 0) secs -= 1;
        fmt();
      }, 1000);
    }
  });
  // Catalog Click-to-Open Filter Drawer / Bottom Sheet
  const filterToggleBtn = document.getElementById('catalog-filter-toggle');
  const filterPanel = document.getElementById('catalog-filter-panel');
  const filterBackdrop = document.getElementById('catalog-filter-backdrop');
  const filterCloseBtn = document.getElementById('catalog-filter-close');
  const filterForm = document.getElementById('catalog-filter-form');

  if (filterToggleBtn && filterPanel && filterBackdrop) {
    let filterCloseTimer = null;

    function openFilterDrawer() {
      clearTimeout(filterCloseTimer);
      filterPanel.removeAttribute('hidden');
      filterPanel.setAttribute('aria-hidden', 'false');
      filterBackdrop.setAttribute('aria-hidden', 'false');
      filterToggleBtn.setAttribute('aria-expanded', 'true');
      document.body.classList.add('filter-drawer-open');
      // Force reflow so slide/fade transition runs cleanly
      void filterPanel.offsetWidth;
      filterBackdrop.classList.add('is-open');
      filterPanel.classList.add('is-open');
      if (filterCloseBtn) {
        filterCloseBtn.focus({ preventScroll: true });
      }
    }

    function closeFilterDrawer(resetForm = true) {
      filterBackdrop.classList.remove('is-open');
      filterPanel.classList.remove('is-open');
      filterPanel.setAttribute('aria-hidden', 'true');
      filterBackdrop.setAttribute('aria-hidden', 'true');
      filterToggleBtn.setAttribute('aria-expanded', 'false');
      document.body.classList.remove('filter-drawer-open');
      if (resetForm && filterForm) {
        filterForm.reset();
      }
      clearTimeout(filterCloseTimer);
      filterCloseTimer = setTimeout(() => {
        if (!filterPanel.classList.contains('is-open')) {
          filterPanel.setAttribute('hidden', '');
        }
      }, 260);
    }

    filterToggleBtn.addEventListener('click', () => {
      const isOpen = filterPanel.classList.contains('is-open');
      if (isOpen) {
        closeFilterDrawer(true);
      } else {
        openFilterDrawer();
      }
    });

    if (filterCloseBtn) {
      filterCloseBtn.addEventListener('click', () => {
        closeFilterDrawer(true);
        filterToggleBtn.focus({ preventScroll: true });
      });
    }

    filterBackdrop.addEventListener('click', () => {
      closeFilterDrawer(true);
      filterToggleBtn.focus({ preventScroll: true });
    });

    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape' && filterPanel.classList.contains('is-open')) {
        closeFilterDrawer(true);
        filterToggleBtn.focus({ preventScroll: true });
      }
    });

    if (filterForm) {
      filterForm.addEventListener('submit', () => {
        closeFilterDrawer(false);
      });
    }
  }
})();
