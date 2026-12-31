
    (function() {
      'use strict';

      const sidebar = document.getElementById('sidebar');
      const mainContent = document.getElementById('mainContent');
      const sidebarToggleDesktop = document.getElementById('sidebarToggleDesktop');
      const hamburgerBtn = document.getElementById('hamburgerBtn');
      const sidebarBackdrop = document.getElementById('sidebarBackdrop');
      const navItems = document.querySelectorAll('.nav-item');

      function isMobile() {
        return window.innerWidth <= 1024;
      }

      function toggleSidebarDesktop() {
        if (isMobile()) return;
        
        sidebar.classList.toggle('collapsed');
        mainContent.classList.toggle('expanded');
        
        const icon = sidebarToggleDesktop.querySelector('i');
        if (sidebar.classList.contains('collapsed')) {
          icon.className = 'bi bi-chevron-double-left';
        } else {
          icon.className = 'bi bi-chevron-double-right';
        }
      }

      function openSidebarMobile() {
        sidebar.classList.add('mobile-open');
        sidebarBackdrop.classList.add('active');
        document.body.style.overflow = 'hidden';
      }

      function closeSidebarMobile() {
        sidebar.classList.remove('mobile-open');
        sidebarBackdrop.classList.remove('active');
        document.body.style.overflow = '';
      }

      function toggleMobileSidebar() {
        if (sidebar.classList.contains('mobile-open')) {
          closeSidebarMobile();
        } else {
          openSidebarMobile();
        }
      }

      sidebarToggleDesktop.addEventListener('click', function(e) {
        e.stopPropagation();
        toggleSidebarDesktop();
      });

      hamburgerBtn.addEventListener('click', function(e) {
        e.stopPropagation();
        toggleMobileSidebar();
      });

      sidebarBackdrop.addEventListener('click', closeSidebarMobile);

navItems.forEach(function(item) {
    item.addEventListener('click', function() {
        if (isMobile()) {
            closeSidebarMobile();
        }
    });
});

      window.addEventListener('resize', function() {
        if (!isMobile() && sidebar.classList.contains('mobile-open')) {
          closeSidebarMobile();
        }
      });

      document.addEventListener('keydown', function(e) {
        if (e.key === 'Escape' && sidebar.classList.contains('mobile-open')) {
          closeSidebarMobile();
        }
      });

      if (typeof lucide !== 'undefined') {
        lucide.createIcons();
      }

      document.querySelector('.profile-trigger')?.addEventListener('click', function() {
        console.log('Profile dropdown clicked');
      });

    })();

(function () {
  'use strict';

  const toasts = document.querySelectorAll('.message-toast[data-auto-dismiss]');
  if (!toasts.length) return;

  toasts.forEach(function (toast) {
    const duration = parseInt(toast.getAttribute('data-auto-dismiss'), 10) || 4000;

    const progressBar = toast.querySelector('.message-progress');
    if (progressBar) {
      progressBar.style.animationDuration = duration + 'ms';
    }

    let dismissTimer = setTimeout(function () {
      hideToast(toast);
    }, duration);

    const closeBtn = toast.querySelector('.message-close');
    if (closeBtn) {
      closeBtn.addEventListener('click', function () {
        clearTimeout(dismissTimer);
        hideToast(toast);
      });
    }

    toast.addEventListener('mouseenter', function () {
      clearTimeout(dismissTimer);
      if (progressBar) progressBar.style.animationPlayState = 'paused';
    });

    toast.addEventListener('mouseleave', function () {
      if (progressBar) progressBar.style.animationPlayState = 'running';
      dismissTimer = setTimeout(function () {
        hideToast(toast);
      }, 1500);
    });
  });

  function hideToast(toast) {
    if (toast.classList.contains('hiding')) return;
    toast.classList.add('hiding');
    toast.addEventListener('animationend', function () {
      toast.remove();
      const container = document.getElementById('messagesContainer');
      if (container && !container.querySelector('.message-toast')) {
        container.remove();
      }
    }, { once: true });
  }
})();    

document.addEventListener('keydown', function (e) {
    if (e.key !== 'Enter' || e.isComposing) return;

    const field = e.target;
    if (!['INPUT', 'SELECT'].includes(field.tagName)) return;   
    if (['submit', 'button', 'reset', 'image', 'file'].includes(field.type)) return;

    const form = field.closest('form');
    if (!form) return;

    e.preventDefault();

    if (e.shiftKey || e.ctrlKey || e.altKey || e.metaKey) return;

    const fields = Array.from(form.querySelectorAll('input, select, textarea')).filter(el =>
        !el.disabled &&
        !['hidden', 'submit', 'button', 'reset', 'image'].includes(el.type) &&
        el.tabIndex >= 0 &&
        el.getClientRects().length > 0
    );

    const index = fields.indexOf(field);
    if (index !== -1 && index < fields.length - 1) {
        fields[index + 1].focus();
    }
}, true);