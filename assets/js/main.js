/* ==========================================================================
   Bibhushan Shree Bastola — portfolio interactions
   Progressive enhancement, no dependencies.
   ========================================================================== */
(function () {
  'use strict';

  var doc = document;
  var root = doc.documentElement;
  var reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  var finePointer = window.matchMedia('(pointer: fine)').matches;

  function $(selector, context) {
    return (context || doc).querySelector(selector);
  }
  function $$(selector, context) {
    return Array.prototype.slice.call((context || doc).querySelectorAll(selector));
  }

  /* ---------- Toast ---------- */
  var toastEl = $('#toast');
  var toastText = $('[data-toast-text]', toastEl || doc);
  var toastTimer = null;

  function showToast(message, isError) {
    if (!toastEl || !toastText) return;
    toastText.textContent = message;
    toastEl.classList.toggle('is-error', Boolean(isError));
    toastEl.classList.add('is-visible');
    window.clearTimeout(toastTimer);
    toastTimer = window.setTimeout(function () {
      toastEl.classList.remove('is-visible');
    }, 3800);
  }

  /* ---------- Global error handling (fail softly) ---------- */
  var errorShown = false;
  function reportUnexpectedError(detail) {
    if (detail) console.error('[portfolio]', detail);
    if (errorShown) return;
    errorShown = true;
    showToast('Something went wrong. Refresh if the page misbehaves.', true);
  }
  window.addEventListener('error', function (event) {
    reportUnexpectedError(event.error || event.message);
  });
  window.addEventListener('unhandledrejection', function (event) {
    reportUnexpectedError(event.reason);
  });

  /* ---------- Reveal on scroll ---------- */
  var revealEls = $$('[data-reveal]');

  function revealAll() {
    revealEls.forEach(function (el) {
      el.classList.add('is-visible');
    });
  }

  if ('IntersectionObserver' in window && revealEls.length) {
    var revealObserver = new IntersectionObserver(
      function (entries) {
        entries.forEach(function (entry) {
          if (entry.isIntersecting) {
            entry.target.classList.add('is-visible');
            revealObserver.unobserve(entry.target);
          }
        });
      },
      { threshold: 0.08, rootMargin: '0px 0px -5% 0px' }
    );
    revealEls.forEach(function (el) {
      revealObserver.observe(el);
    });
  } else {
    revealAll();
  }

  // The hero is above the fold at every size — reveal it as one choreographed
  // entrance instead of waiting for the intersection band.
  var heroRevealEls = $$('.hero [data-reveal]');
  if (heroRevealEls.length) {
    window.setTimeout(function () {
      heroRevealEls.forEach(function (el) {
        el.classList.add('is-visible');
      });
    }, 80);
  }

  /* ---------- Header state + scroll progress + ambient parallax ---------- */
  var header = $('[data-header]');
  var progress = $('[data-progress]');
  var blobs = $$('.blob');
  var scrollQueued = false;

  function updateScrollUI() {
    var y = window.scrollY || window.pageYOffset || 0;

    if (header) header.classList.toggle('is-scrolled', y > 14);

    if (progress) {
      var range = root.scrollHeight - window.innerHeight;
      var ratio = range > 0 ? Math.min(1, Math.max(0, y / range)) : 0;
      progress.style.transform = 'scaleX(' + ratio.toFixed(4) + ')';
    }

    if (y < 160) setActive('');

    if (blobs.length && !reduceMotion) {
      var speeds = [0.035, -0.026, 0.02];
      blobs.forEach(function (blob, index) {
        var speed = speeds[index] || 0;
        blob.style.setProperty('--py', (y * speed).toFixed(2) + 'px');
        blob.style.setProperty('--px', (y * speed * 0.55).toFixed(2) + 'px');
      });
    }

    scrollQueued = false;
  }

  function onScroll() {
    if (scrollQueued) return;
    scrollQueued = true;
    window.requestAnimationFrame(updateScrollUI);
  }

  window.addEventListener('scroll', onScroll, { passive: true });
  updateScrollUI();

  /* ---------- Mobile navigation ---------- */
  var nav = $('.nav');
  var navToggle = $('[data-nav-toggle]');
  var navLinks = $('#nav-links');

  function setNav(open) {
    if (!nav || !navToggle) return;
    nav.classList.toggle('is-open', open);
    navToggle.setAttribute('aria-expanded', open ? 'true' : 'false');
    navToggle.setAttribute('aria-label', open ? 'Close navigation' : 'Open navigation');
  }

  if (nav && navToggle && navLinks) {
    navToggle.addEventListener('click', function () {
      setNav(!nav.classList.contains('is-open'));
    });

    navLinks.addEventListener('click', function (event) {
      if (event.target.closest('a')) setNav(false);
    });

    doc.addEventListener('click', function (event) {
      if (!nav.classList.contains('is-open')) return;
      if (!nav.contains(event.target)) setNav(false);
    });

    doc.addEventListener('keydown', function (event) {
      if (event.key === 'Escape' && nav.classList.contains('is-open')) {
        setNav(false);
        navToggle.focus();
      }
    });

    var resizeTimer = null;
    window.addEventListener('resize', function () {
      window.clearTimeout(resizeTimer);
      resizeTimer = window.setTimeout(function () {
        if (window.innerWidth > 860) setNav(false);
      }, 120);
    });
  }

  /* ---------- Active section in nav ---------- */
  var navTargets = {};
  $$('[data-nav]').forEach(function (link) {
    var id = (link.getAttribute('href') || '').replace('#', '');
    if (id) navTargets[id] = link;
  });

  var spySections = $$('main section[id]').filter(function (section) {
    return Boolean(navTargets[section.id]);
  });

  function setActive(id) {
    if (!navTargets) return;
    Object.keys(navTargets).forEach(function (key) {
      var link = navTargets[key];
      var active = key === id;
      link.classList.toggle('is-active', active);
      if (active) link.setAttribute('aria-current', 'true');
      else link.removeAttribute('aria-current');
    });
  }

  if ('IntersectionObserver' in window && spySections.length) {
    var spy = new IntersectionObserver(
      function (entries) {
        entries.forEach(function (entry) {
          if (entry.isIntersecting) setActive(entry.target.id);
        });
      },
      { rootMargin: '-42% 0px -52% 0px', threshold: 0 }
    );
    spySections.forEach(function (section) {
      spy.observe(section);
    });
  }

  /* ---------- Specular sheen follows the pointer ---------- */
  doc.addEventListener(
    'pointermove',
    function (event) {
      var target = event.target;
      if (!target || !target.closest) return;
      var glass = target.closest('.glass');
      if (!glass) return;
      var rect = glass.getBoundingClientRect();
      if (!rect.width || !rect.height) return;
      glass.style.setProperty('--mx', (((event.clientX - rect.left) / rect.width) * 100).toFixed(2) + '%');
      glass.style.setProperty('--my', (((event.clientY - rect.top) / rect.height) * 100).toFixed(2) + '%');
    },
    { passive: true }
  );

  /* ---------- Cursor light ---------- */
  var cursorGlow = $('.cursor-glow');
  if (cursorGlow && finePointer && !reduceMotion) {
    var gx = window.innerWidth / 2;
    var gy = window.innerHeight / 2;
    var cx = gx;
    var cy = gy;
    var glowFrame = null;

    function paintGlow() {
      glowFrame = null;
      cx += (gx - cx) * 0.14;
      cy += (gy - cy) * 0.14;
      cursorGlow.style.transform = 'translate3d(' + cx.toFixed(1) + 'px,' + cy.toFixed(1) + 'px,0)';
      if (Math.abs(gx - cx) > 0.4 || Math.abs(gy - cy) > 0.4) {
        glowFrame = window.requestAnimationFrame(paintGlow);
      }
    }

    window.addEventListener(
      'pointermove',
      function (event) {
        gx = event.clientX;
        gy = event.clientY;
        root.classList.add('cursor-ready');
        if (!glowFrame) glowFrame = window.requestAnimationFrame(paintGlow);
      },
      { passive: true }
    );
  }

  /* ---------- Card tilt ---------- */
  if (finePointer && !reduceMotion) {
    $$('[data-tilt]').forEach(function (card) {
      var frame = null;
      var rx = 0;
      var ry = 0;
      var strength = 5.5;

      function applyTilt() {
        frame = null;
        card.style.transform =
          'perspective(1000px) rotateX(' + rx.toFixed(2) + 'deg) rotateY(' + ry.toFixed(2) + 'deg)';
      }

      card.addEventListener(
        'pointermove',
        function (event) {
          var rect = card.getBoundingClientRect();
          if (!rect.width || !rect.height) return;
          var px = (event.clientX - rect.left) / rect.width;
          var py = (event.clientY - rect.top) / rect.height;
          ry = (px - 0.5) * strength * 2;
          rx = (0.5 - py) * strength * 2;
          card.classList.add('is-tilting');
          if (!frame) frame = window.requestAnimationFrame(applyTilt);
        },
        { passive: true }
      );

      card.addEventListener('pointerleave', function () {
        card.classList.remove('is-tilting');
        card.style.transform = '';
        rx = 0;
        ry = 0;
      });
    });
  }

  /* ---------- Magnetic buttons ---------- */
  if (finePointer && !reduceMotion) {
    $$('.magnetic').forEach(function (button) {
      button.addEventListener(
        'pointermove',
        function (event) {
          var rect = button.getBoundingClientRect();
          var x = (event.clientX - rect.left - rect.width / 2) * 0.14;
          var y = (event.clientY - rect.top - rect.height / 2) * 0.2;
          button.style.setProperty('--tx', x.toFixed(2) + 'px');
          button.style.setProperty('--ty', y.toFixed(2) + 'px');
        },
        { passive: true }
      );

      button.addEventListener('pointerleave', function () {
        button.style.setProperty('--tx', '0px');
        button.style.setProperty('--ty', '0px');
      });
    });
  }

  /* ---------- Copy email ---------- */
  function legacyCopy(text) {
    return new Promise(function (resolve, reject) {
      try {
        var area = doc.createElement('textarea');
        area.value = text;
        area.setAttribute('readonly', '');
        area.style.position = 'fixed';
        area.style.left = '-9999px';
        area.style.top = '0';
        doc.body.appendChild(area);
        area.select();
        var ok = doc.execCommand('copy');
        doc.body.removeChild(area);
        if (ok) resolve();
        else reject(new Error('Copy command failed'));
      } catch (error) {
        reject(error);
      }
    });
  }

  function copyText(text) {
    if (navigator.clipboard && window.isSecureContext) {
      return navigator.clipboard.writeText(text).catch(function () {
        return legacyCopy(text);
      });
    }
    return legacyCopy(text);
  }

  $$('[data-copy-email]').forEach(function (button) {
    var label = $('[data-copy-label]', button);
    var original = label ? label.textContent : '';
    var resetTimer = null;

    button.addEventListener('click', function () {
      var email = button.getAttribute('data-copy-email');
      if (!email) return;

      copyText(email)
        .then(function () {
          button.classList.add('is-copied');
          if (label) label.textContent = 'Copied';
          showToast('Email copied to clipboard');
          window.clearTimeout(resetTimer);
          resetTimer = window.setTimeout(function () {
            button.classList.remove('is-copied');
            if (label) label.textContent = original;
          }, 2400);
        })
        .catch(function (error) {
          console.error('[portfolio] copy failed', error);
          showToast('Could not copy. Email: ' + email, true);
        });
    });
  });

  /* ---------- Kathmandu clock ---------- */
  var clock = $('[data-clock]');
  if (clock) {
    var formatter = null;
    try {
      formatter = new Intl.DateTimeFormat('en-US', {
        timeZone: 'Asia/Kathmandu',
        hour: 'numeric',
        minute: '2-digit',
        hour12: true
      });
    } catch (error) {
      formatter = null;
    }

    var tick = function () {
      var time;
      try {
        time = formatter ? formatter.format(new Date()) : new Date().toLocaleTimeString();
      } catch (error) {
        time = '';
      }
      clock.textContent = time ? 'Kathmandu · ' + time : 'Kathmandu, Nepal';
    };

    tick();
    window.setInterval(tick, 30000);
  }

  /* ---------- Year ---------- */
  $$('[data-year]').forEach(function (el) {
    el.textContent = String(new Date().getFullYear());
  });

  /* ---------- Contact form ---------- */
  var form = $('#contact-form');
  if (form) {
    var statusEl = $('#form-status');
    var submitBtn = $('[data-submit]', form);
    var submitLabel = submitBtn ? $('.btn-label', submitBtn) : null;
    var hp = form.elements.company;
    var fields = {
      name: form.elements.name,
      email: form.elements.email,
      message: form.elements.message
    };
    var attempted = false;

    var validators = {
      name: function (value) {
        return value.length >= 2 ? '' : 'Please enter your name.';
      },
      email: function (value) {
        return /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(value) ? '' : 'Please enter a valid email address.';
      },
      message: function (value) {
        return value.length >= 10 ? '' : 'Please write at least 10 characters.';
      }
    };

    function fieldWrap(el) {
      return el && el.closest ? el.closest('.field') : null;
    }

    function validateField(key) {
      var el = fields[key];
      if (!el) return true;
      var message = validators[key](el.value.trim());
      var wrap = fieldWrap(el);
      var errorEl = wrap ? $('[data-error-for="' + key + '"]', wrap) : null;

      if (errorEl) errorEl.textContent = message;
      if (wrap) wrap.classList.toggle('has-error', Boolean(message));
      if (message) el.setAttribute('aria-invalid', 'true');
      else el.removeAttribute('aria-invalid');

      return !message;
    }

    function validateAll() {
      var valid = true;
      Object.keys(fields).forEach(function (key) {
        if (!validateField(key)) valid = false;
      });
      return valid;
    }

    function clearErrors() {
      Object.keys(fields).forEach(function (key) {
        var el = fields[key];
        if (!el) return;
        var wrap = fieldWrap(el);
        var errorEl = wrap ? $('[data-error-for="' + key + '"]', wrap) : null;
        if (errorEl) errorEl.textContent = '';
        if (wrap) wrap.classList.remove('has-error');
        el.removeAttribute('aria-invalid');
      });
    }

    function setStatus(message, type) {
      if (!statusEl) return;
      statusEl.className = 'form-status' + (type ? ' is-' + type : '');
      statusEl.textContent = message;
    }

    function setLoading(loading) {
      if (!submitBtn) return;
      submitBtn.disabled = loading;
      submitBtn.classList.toggle('is-loading', loading);
      submitBtn.setAttribute('aria-busy', loading ? 'true' : 'false');
      if (submitLabel) submitLabel.textContent = loading ? 'Sending…' : 'Send message';
    }

    Object.keys(fields).forEach(function (key) {
      var el = fields[key];
      if (!el) return;
      el.addEventListener('blur', function () {
        var wrap = fieldWrap(el);
        if (attempted || (wrap && wrap.classList.contains('has-error'))) validateField(key);
      });
      el.addEventListener('input', function () {
        if (attempted) validateField(key);
      });
    });

    form.addEventListener('submit', function (event) {
      event.preventDefault();
      attempted = true;

      if (!validateAll()) {
        setStatus('Please fix the highlighted fields and try again.', 'error');
        var firstInvalid = $('.field.has-error input, .field.has-error textarea', form);
        if (firstInvalid) firstInvalid.focus();
        return;
      }

      // Honeypot: quietly accept without sending.
      if (hp && hp.value.trim()) {
        form.reset();
        clearErrors();
        setStatus('Thanks — your message has been received.', 'success');
        return;
      }

      var data = {
        name: fields.name.value.trim(),
        email: fields.email.value.trim(),
        message: fields.message.value.trim()
      };

      var endpoint = (form.getAttribute('data-endpoint') || '').trim();
      if (endpoint) {
        postToEndpoint(endpoint, data);
      } else {
        openMailClient(data);
      }
    });

    function openMailClient(data) {
      setLoading(false);

      var action = form.getAttribute('action') || 'mailto:bibhushanbastola@gmail.com';
      var address = action.replace(/^mailto:/i, '').split('?')[0] || 'bibhushanbastola@gmail.com';
      var subject = 'Portfolio enquiry from ' + data.name;
      var body = 'Name: ' + data.name + '\nEmail: ' + data.email + '\n\n' + data.message;
      var href =
        'mailto:' +
        address +
        '?subject=' +
        encodeURIComponent(subject) +
        '&body=' +
        encodeURIComponent(body);

      if (!statusEl) {
        window.location.href = href;
        return;
      }

      statusEl.className = 'form-status is-success';
      statusEl.textContent = 'Opening your email app… If nothing happens, ';
      var fallback = doc.createElement('a');
      fallback.href = href;
      fallback.textContent = 'send it directly';
      statusEl.appendChild(fallback);
      statusEl.appendChild(doc.createTextNode('.'));

      window.setTimeout(function () {
        try {
          window.location.href = href;
        } catch (error) {
          console.error('[portfolio] mailto failed', error);
        }
      }, 150);
    }

    function postToEndpoint(endpoint, data) {
      setLoading(true);
      setStatus('Sending…', '');

      var controller = 'AbortController' in window ? new AbortController() : null;
      var timer = controller
        ? window.setTimeout(function () {
            controller.abort();
          }, 12000)
        : null;

      fetch(endpoint, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
        body: JSON.stringify(data),
        signal: controller ? controller.signal : undefined
      })
        .then(function (response) {
          if (!response.ok) throw new Error('Request failed with status ' + response.status);
          return response.json().catch(function () {
            return {};
          });
        })
        .then(function () {
          if (timer) window.clearTimeout(timer);
          setLoading(false);
          setStatus('Message sent. Thanks for reaching out — I’ll get back to you soon.', 'success');
          form.reset();
          clearErrors();
          attempted = false;
        })
        .catch(function (error) {
          if (timer) window.clearTimeout(timer);
          setLoading(false);
          var message =
            error && error.name === 'AbortError'
              ? 'That took too long. Please try again, or email me directly at bibhushanbastola@gmail.com.'
              : 'The message could not be sent. Please try again, or email me directly at bibhushanbastola@gmail.com.';
          setStatus(message, 'error');
          if (error && error.name !== 'AbortError') console.error('[portfolio] form failed', error);
        });
    }
  }

  /* ---------- Connectivity feedback ---------- */
  window.addEventListener('offline', function () {
    showToast('You’re offline. The page still works.', true);
  });
  window.addEventListener('online', function () {
    showToast('Back online.', false);
  });

  /* ---------- Ready flag used by the <head> safety net ---------- */
  window.__portfolioReady = true;
})();
