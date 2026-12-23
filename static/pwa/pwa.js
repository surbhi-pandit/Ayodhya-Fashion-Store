(function () {
  'use strict';

  var deferredPrompt = null;
  var waitingWorker = null;
  var isInstalled = false;

  var installButtons = function () {
    return document.querySelectorAll('[data-pwa-install-btn]');
  };
  var hideWhenInstalledEls = function () {
    return document.querySelectorAll('[data-pwa-hide-installed]');
  };
  var installedBadges = function () {
    return document.querySelectorAll('[data-pwa-installed-badge]');
  };

  function checkStandaloneMode() {
    var mqStandalone = window.matchMedia && window.matchMedia('(display-mode: standalone)').matches;
    var iosStandalone = Boolean(window.navigator && window.navigator.standalone);
    return Boolean(mqStandalone || iosStandalone);
  }

  function isCheckoutOrPaymentRoute() {
    var path = window.location.pathname || '';
    return path.startsWith('/checkout') || path.startsWith('/payment/');
  }

  function showToast(msg) {
    var toast = document.getElementById('store-toast');
    if (!toast) return;
    toast.textContent = msg;
    toast.classList.add('is-visible');
    clearTimeout(toast.__pwaTimer);
    toast.__pwaTimer = setTimeout(function () {
      toast.classList.remove('is-visible');
    }, 3200);
  }

  function syncInstallUI() {
    installButtons().forEach(function (btn) {
      btn.hidden = isInstalled;
    });
    hideWhenInstalledEls().forEach(function (el) {
      el.hidden = isInstalled;
    });
    installedBadges().forEach(function (badge) {
      badge.hidden = !isInstalled;
    });
  }

  function openHelpModal() {
    var modal = document.getElementById('pwa-help-backdrop');
    if (modal) modal.classList.add('is-open');
  }

  function closeHelpModal() {
    var modal = document.getElementById('pwa-help-backdrop');
    if (modal) modal.classList.remove('is-open');
  }

  function showUpdateBar(worker) {
    waitingWorker = worker;
    // Do not interrupt active checkout or payment flows with reload prompts
    if (isCheckoutOrPaymentRoute()) return;
    var bar = document.getElementById('pwa-update-bar');
    if (bar) bar.classList.add('is-visible');
  }

  function handleInstallClick(event) {
    event.preventDefault();
    if (isInstalled) {
      showToast('Ayodhya Fashion is already installed on this device.');
      return;
    }

    if (deferredPrompt) {
      deferredPrompt.prompt();
      deferredPrompt.userChoice
        .then(function (choice) {
          if (choice && choice.outcome === 'accepted') {
            isInstalled = true;
            deferredPrompt = null;
            syncInstallUI();
            showToast('Ayodhya Fashion is being added to your home screen!');
          } else {
            showToast('Installation dismissed. You can install anytime from the menu.');
          }
        })
        .catch(function () {
          openHelpModal();
        });
      return;
    }

    // Browser did not fire beforeinstallprompt (e.g. iOS Safari or already dismissed)
    openHelpModal();
  }

  function syncNetworkStatus() {
    var strip = document.getElementById('pwa-offline-strip');
    if (!strip) return;
    if (navigator.onLine) {
      strip.classList.remove('is-visible');
    } else {
      strip.classList.add('is-visible');
    }
  }

  function registerServiceWorker() {
    if (!('serviceWorker' in navigator)) return;

    window.addEventListener('load', function () {
      navigator.serviceWorker
        .register('/sw.js', { scope: '/' })
        .then(function (registration) {
          if (registration.waiting) {
            showUpdateBar(registration.waiting);
          }

          registration.addEventListener('updatefound', function () {
            var newWorker = registration.installing;
            if (!newWorker) return;
            newWorker.addEventListener('statechange', function () {
              if (newWorker.state === 'installed' && navigator.serviceWorker.controller) {
                showUpdateBar(newWorker);
              }
            });
          });
        })
        .catch(function () {
          // Silently ignore SW registration errors in unsupported/insecure contexts
        });

      var refreshing = false;
      navigator.serviceWorker.addEventListener('controllerchange', function () {
        if (refreshing || isCheckoutOrPaymentRoute()) return;
        refreshing = true;
        window.location.reload();
      });
    });
  }

  // Detect standalone / installed state on startup
  isInstalled = checkStandaloneMode();
  syncInstallUI();

  window.addEventListener('beforeinstallprompt', function (e) {
    e.preventDefault();
    deferredPrompt = e;
    isInstalled = false;
    syncInstallUI();
  });

  window.addEventListener('appinstalled', function () {
    isInstalled = true;
    deferredPrompt = null;
    syncInstallUI();
    closeHelpModal();
    showToast('Ayodhya Fashion installed successfully! Open it from your home screen.');
  });

  document.addEventListener('click', function (e) {
    if (e.target.closest('[data-pwa-install-btn]')) {
      handleInstallClick(e);
      return;
    }
    if (e.target.closest('[data-pwa-help-close]') || e.target.id === 'pwa-help-backdrop') {
      closeHelpModal();
      return;
    }
    if (e.target.closest('#pwa-update-apply-btn')) {
      if (waitingWorker) {
        waitingWorker.postMessage({ type: 'SKIP_WAITING' });
      } else {
        window.location.reload();
      }
      return;
    }
    if (e.target.closest('#pwa-update-dismiss-btn')) {
      var bar = document.getElementById('pwa-update-bar');
      if (bar) bar.classList.remove('is-visible');
    }
  });

  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape') closeHelpModal();
  });

  window.addEventListener('online', function () {
    syncNetworkStatus();
    showToast('You are back online.');
  });
  window.addEventListener('offline', function () {
    syncNetworkStatus();
    showToast('You are offline. Checkout & live updates require internet.');
  });

  syncNetworkStatus();
  registerServiceWorker();
})();
