(function () {
  'use strict';

  var state = {
    csrf: '',
    settings: null,
    cards: [],
    sends: [],
    messages: [],
    smtp: null,
    publicUrl: '',
    activeCard: null
  };

  function $(selector, root) {
    return (root || document).querySelector(selector);
  }
  function $$(selector, root) {
    return Array.prototype.slice.call((root || document).querySelectorAll(selector));
  }
  function el(tag, className, text) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  /* ---------------- api ---------------- */

  function api(path, options) {
    options = options || {};
    var method = options.method || 'GET';
    var headers = { Accept: 'application/json' };
    if (options.body !== undefined) headers['Content-Type'] = 'application/json';
    if (state.csrf && method !== 'GET') headers['X-CSRF-Token'] = state.csrf;

    return fetch(path, {
      method: method,
      headers: headers,
      credentials: 'same-origin',
      body: options.body === undefined ? undefined : JSON.stringify(options.body)
    }).then(function (response) {
      return response.json().catch(function () { return {}; }).then(function (data) {
        if (!response.ok) {
          var error = new Error(data.error || 'Request failed (' + response.status + ')');
          error.status = response.status;
          error.data = data;
          throw error;
        }
        return data;
      });
    });
  }

  function toast(message, type) {
    var node = $('#toast');
    node.textContent = message;
    node.className = 'toast is-visible' + (type ? ' is-' + type : '');
    node.hidden = false;
    window.clearTimeout(toast.timer);
    toast.timer = window.setTimeout(function () {
      node.className = 'toast' + (type ? ' is-' + type : '');
      window.setTimeout(function () { node.hidden = true; }, 250);
    }, 3600);
  }

  function fmt(ts) {
    if (!ts) return '—';
    try {
      return new Date(ts * 1000).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' });
    } catch (error) {
      return '—';
    }
  }

  function copyText(text) {
    if (navigator.clipboard && window.isSecureContext) {
      return navigator.clipboard.writeText(text);
    }
    return new Promise(function (resolve, reject) {
      try {
        var area = document.createElement('textarea');
        area.value = text;
        area.style.position = 'fixed';
        area.style.left = '-9999px';
        document.body.appendChild(area);
        area.select();
        var ok = document.execCommand('copy');
        document.body.removeChild(area);
        if (ok) resolve();
        else reject(new Error('Copy failed'));
      } catch (error) {
        reject(error);
      }
    });
  }

  /* ---------------- views ---------------- */

  function showLogin(message) {
    $('#app-view').hidden = true;
    $('#login-view').hidden = false;
    $('#login-error').textContent = message || '';
    $('#password').value = '';
    $('#password').focus();
  }

  function showApp() {
    $('#login-view').hidden = true;
    $('#app-view').hidden = false;
    document.title = 'Portfolio admin';
  }

  function setLoginError(message) {
    $('#login-error').textContent = message || '';
  }

  /* ---------------- loading ---------------- */

  function boot() {
    api('/api/me')
      .then(function (me) {
        state.csrf = me.csrf;
        state.smtp = me.smtp;
        state.publicUrl = me.public_url;
        showApp();
        renderSmtp();
        return refreshAll();
      })
      .catch(function (error) {
        if (error.status === 401) {
          showLogin();
        } else {
          showLogin();
          setLoginError(error.message);
        }
      });
  }

  function refreshAll() {
    return Promise.all([loadSettings(), loadStats(), loadCards(), loadSends(), loadMessages()]);
  }

  function loadSettings() {
    return api('/api/settings').then(function (data) {
      state.settings = data.settings;
      state.smtp = data.smtp;
      state.publicUrl = data.public_url;
      fillSettings();
      renderSmtp();
    });
  }

  function fillSettings() {
    var settings = state.settings;
    if (!settings) return;
    var profile = settings.profile;
    var card = settings.card;

    $('#p-name').value = profile.name || '';
    $('#p-role').value = profile.role || '';
    $('#p-tagline').value = profile.tagline || '';
    $('#p-email').value = profile.email || '';
    $('#p-phone').value = profile.phone || '';
    $('#p-location').value = profile.location || '';
    $('#p-availability').value = profile.availability || '';
    $('#p-website').value = profile.website || '';
    $('#p-skills').value = (profile.skills || []).join(', ');
    $('#p-links').value = (profile.links || [])
      .map(function (link) { return link.label + ' | ' + link.url; })
      .join('\n');
    $('#p-accent').value = card.accent || '#a78bfa';
    $('#p-expiry').value = card.expires_days === 0 ? 0 : card.expires_days || 90;
    $('#p-note').value = card.note || '';
  }

  function renderSmtp() {
    var pill = $('#smtp-pill');
    var note = $('#send-delivery-note');
    if (!state.smtp) return;
    if (state.smtp.configured) {
      pill.textContent = 'Email connected';
      pill.className = 'pill is-live';
      if (note) {
        note.textContent = 'Emails are sent through ' + state.smtp.host +
          '. Each visitor receives a private link to your card.';
      }
    } else {
      pill.textContent = 'Dry-run email';
      pill.className = 'pill is-dry';
      if (note) {
        note.textContent = 'SMTP is not configured, so nothing is emailed. ' +
          'Each send is saved to backend/data/outbox.jsonl and the private link appears here so you can send it yourself.';
      }
    }
  }

  function loadStats() {
    return api('/api/stats').then(function (data) {
      var stats = data.stats;
      state.smtp = data.smtp;
      $('#stat-cards').textContent = stats.cards_active;
      $('#stat-cards-note').textContent = stats.cards_total + ' created in total';
      $('#stat-sends').textContent = stats.sends_total;
      $('#stat-sends-note').textContent = stats.sends_sent + ' delivered by email';
      $('#stat-messages').textContent = stats.messages_unread;
      $('#stat-messages-note').textContent = stats.messages_total + ' in the inbox';

      var badge = $('#unread-badge');
      if (stats.messages_unread > 0) {
        badge.hidden = false;
        badge.textContent = String(stats.messages_unread);
      } else {
        badge.hidden = true;
      }
    });
  }

  function loadCards() {
    return api('/api/cards').then(function (data) {
      state.cards = data.cards;
      renderCards();
      updateCardLinks();
    });
  }

  function updateCardLinks() {
    var active = null;
    for (var i = 0; i < state.cards.length; i += 1) {
      if (state.cards[i].state === 'active') { active = state.cards[i]; break; }
    }
    state.activeCard = active;

    var url = active ? active.url : '';
    var open = $('#open-card');
    var preview = $('#profile-preview');
    var overviewOpen = $('#overview-open');
    var overviewCopy = $('#overview-copy');
    var overviewUrl = $('#overview-card-url');
    var hint = $('#overview-card-hint');

    [open, preview, overviewOpen].forEach(function (link) {
      if (!link) return;
      if (active) {
        link.href = url;
        link.hidden = false;
        link.removeAttribute('aria-disabled');
      } else {
        link.href = '#';
        link.hidden = true;
      }
    });

    if (overviewCopy) overviewCopy.hidden = !active;
    if (overviewUrl) {
      overviewUrl.hidden = !active;
      overviewUrl.textContent = url;
    }
    if (hint) hint.hidden = !!active;
  }

  function renderCards() {
    var body = $('#cards-body');
    body.textContent = '';
    var empty = $('#cards-empty');
    empty.hidden = state.cards.length !== 0;

    state.cards.forEach(function (card) {
      var row = document.createElement('tr');
      row.appendChild(el('td', '', card.label || 'Visiting card'));

      var stateCell = document.createElement('td');
      stateCell.appendChild(el('span', 'tag ' + card.state, card.state));
      row.appendChild(stateCell);

      row.appendChild(el('td', '', card.expires ? fmt(card.expires_at) : 'Never'));

      var actionsCell = document.createElement('td');
      actionsCell.className = 'right';
      var actions = el('div', 'actions');

      var open = document.createElement('a');
      open.className = 'link-btn';
      open.href = card.url;
      open.target = '_blank';
      open.rel = 'noopener';
      open.textContent = 'Open';
      actions.appendChild(open);

      var copy = el('button', 'link-btn', 'Copy');
      copy.type = 'button';
      copy.setAttribute('data-copy', card.url);
      actions.appendChild(copy);

      if (card.state === 'active') {
        var revoke = el('button', 'link-btn danger', 'Revoke');
        revoke.type = 'button';
        revoke.setAttribute('data-revoke', card.id);
        actions.appendChild(revoke);
      }

      var remove = el('button', 'link-btn danger', 'Delete');
      remove.type = 'button';
      remove.setAttribute('data-delete-card', card.id);
      actions.appendChild(remove);

      actionsCell.appendChild(actions);
      row.appendChild(actionsCell);
      body.appendChild(row);
    });
  }

  function loadSends() {
    return api('/api/sends').then(function (data) {
      state.sends = data.sends;
      renderSends();
    });
  }

  function renderSends() {
    var body = $('#sends-body');
    body.textContent = '';
    $('#sends-empty').hidden = state.sends.length !== 0;

    state.sends.forEach(function (send) {
      var row = document.createElement('tr');

      var who = document.createElement('td');
      who.appendChild(el('div', '', send.name || send.email));
      if (send.name) who.appendChild(el('div', 'hint', send.email));
      row.appendChild(who);

      var statusCell = document.createElement('td');
      var label = send.status === 'dry-run' ? 'dry-run' : send.status;
      statusCell.appendChild(el('span', 'tag ' + send.status, label));
      row.appendChild(statusCell);

      row.appendChild(el('td', '', fmt(send.created_at)));

      var actionsCell = document.createElement('td');
      actionsCell.className = 'right';
      var actions = el('div', 'actions');
      var open = document.createElement('a');
      open.className = 'link-btn';
      open.href = send.card_url;
      open.target = '_blank';
      open.rel = 'noopener';
      open.textContent = 'Open';
      actions.appendChild(open);
      var copy = el('button', 'link-btn', 'Copy');
      copy.type = 'button';
      copy.setAttribute('data-copy', send.card_url);
      actions.appendChild(copy);
      actionsCell.appendChild(actions);
      row.appendChild(actionsCell);
      body.appendChild(row);
    });
  }

  function loadMessages() {
    return api('/api/messages').then(function (data) {
      state.messages = data.messages;
      renderMessages();
    });
  }

  function renderMessages() {
    var list = $('#messages-list');
    list.textContent = '';
    $('#messages-empty').hidden = state.messages.length !== 0;

    state.messages.forEach(function (message) {
      var card = el('article', 'message glass' + (message.read ? '' : ' is-unread'));

      var head = el('div', 'message-head');
      var who = el('div', '');
      who.appendChild(el('span', 'message-name', message.name));
      who.appendChild(document.createTextNode(' '));
      var mail = document.createElement('a');
      mail.className = 'message-email';
      mail.href = 'mailto:' + message.email;
      mail.textContent = message.email;
      who.appendChild(mail);
      head.appendChild(who);
      head.appendChild(el('span', 'message-time', fmt(message.created_at)));
      card.appendChild(head);

      var text = el('p', 'message-text', message.message);
      card.appendChild(text);

      var actions = el('div', 'message-actions');

      var reply = document.createElement('a');
      reply.className = 'link-btn';
      reply.href = 'mailto:' + message.email +
        '?subject=' + encodeURIComponent('Re: your message') +
        '&body=' + encodeURIComponent('\n\n---\nOriginal message:\n' + message.message);
      reply.textContent = 'Reply';
      actions.appendChild(reply);

      if (!message.read) {
        var read = el('button', 'link-btn', 'Mark read');
        read.type = 'button';
        read.setAttribute('data-read', message.id);
        actions.appendChild(read);
      }

      var del = el('button', 'link-btn danger', 'Delete');
      del.type = 'button';
      del.setAttribute('data-delete-message', message.id);
      actions.appendChild(del);

      card.appendChild(actions);
      list.appendChild(card);
    });
  }

  /* ---------------- actions ---------------- */

  function saveProfile(event) {
    event.preventDefault();
    var button = $('#profile-save');
    var status = $('#profile-state');
    status.textContent = '';

    var skills = $('#p-skills').value.split(',')
      .map(function (item) { return item.trim(); })
      .filter(Boolean)
      .slice(0, 12);

    var links = $('#p-links').value.split('\n')
      .map(function (line) { return line.trim(); })
      .filter(Boolean)
      .map(function (line) {
        var parts = line.split('|');
        return { label: (parts[0] || '').trim(), url: (parts[1] || '').trim() };
      })
      .filter(function (link) { return link.label && link.url; })
      .slice(0, 8);

    var payload = {
      profile: {
        name: $('#p-name').value.trim(),
        role: $('#p-role').value.trim(),
        tagline: $('#p-tagline').value.trim(),
        email: $('#p-email').value.trim(),
        phone: $('#p-phone').value.trim(),
        location: $('#p-location').value.trim(),
        website: $('#p-website').value.trim(),
        availability: $('#p-availability').value.trim(),
        skills: skills,
        links: links
      },
      card: {
        accent: $('#p-accent').value,
        expires_days: Number($('#p-expiry').value || 0),
        note: $('#p-note').value.trim()
      }
    };

    button.disabled = true;
    api('/api/settings', { method: 'PUT', body: payload })
      .then(function (data) {
        state.settings = data.settings;
        status.textContent = 'Saved';
        status.className = 'save-state is-ok';
        toast('Card details saved.', 'success');
        return Promise.all([loadCards(), loadSends()]);
      })
      .catch(function (error) {
        status.textContent = error.message;
        status.className = 'save-state is-error';
        toast(error.message, 'error');
        handleAuth(error);
      })
      .then(function () {
        button.disabled = false;
        window.setTimeout(function () { status.textContent = ''; }, 4000);
      });
  }

  function sendCard(event) {
    event.preventDefault();
    var button = $('#send-button');
    var status = $('#send-state');
    status.textContent = '';

    var payload = {
      email: $('#s-email').value.trim(),
      name: $('#s-name').value.trim(),
      note: $('#s-note').value.trim()
    };

    button.disabled = true;
    button.textContent = 'Sending…';
    status.textContent = '';

    api('/api/send', { method: 'POST', body: payload })
      .then(function (data) {
        showSendResult(data, false);
        if (data.status === 'sent') {
          toast('Visiting card sent.', 'success');
        } else if (data.status === 'dry-run') {
          toast('Dry-run: link created, email not sent.', 'success');
        }
        $('#send-form').reset();
        return Promise.all([loadSends(), loadStats(), loadCards()]);
      })
      .catch(function (error) {
        var data = error.data || {};
        if (data.url) showSendResult(data, true);
        toast(error.message, 'error');
        handleAuth(error);
      })
      .then(function () {
        button.disabled = false;
        button.textContent = 'Send visiting card';
      });
  }

  function showSendResult(data, failed) {
    var box = $('#send-result');
    var title = $('#result-title');
    var url = $('#result-url');
    var open = $('#result-open');
    box.hidden = false;
    box.className = 'result' + (failed ? ' is-error' : '');

    if (failed) {
      title.textContent = 'The email failed, but the card link is ready:';
    } else if (data.status === 'sent') {
      title.textContent = 'Card sent by email.';
    } else {
      title.textContent = 'Dry-run: the email was not sent, but the card link is ready.';
    }

    url.textContent = data.url || '';
    open.href = data.url || '#';
    open.hidden = !data.url;
  }

  function createLink(event) {
    event.preventDefault();
    var button = $('#link-create');
    var label = $('#l-label').value.trim();
    var expiry = $('#l-expiry').value;
    var payload = { label: label };
    if (expiry !== '') payload.expires_days = Number(expiry);

    button.disabled = true;
    api('/api/cards', { method: 'POST', body: payload })
      .then(function (data) {
        $('#link-form').reset();
        toast('Link created.', 'success');
        return Promise.all([loadCards(), loadStats()]);
      })
      .catch(function (error) {
        toast(error.message, 'error');
        handleAuth(error);
      })
      .then(function () { button.disabled = false; });
  }

  function handleAuth(error) {
    if (error && error.status === 401) {
      showLogin('Your session expired. Please sign in again.');
    }
  }

  function onListClick(event) {
    var target = event.target.closest ? event.target.closest('button') : null;
    if (!target) return;

    var revokeId = target.getAttribute('data-revoke');
    if (revokeId) {
      if (!window.confirm('Revoke this link? The visitor will no longer be able to open it.')) return;
      api('/api/cards/' + encodeURIComponent(revokeId) + '/revoke', { method: 'POST' })
        .then(function () {
          toast('Link revoked.', 'success');
          return Promise.all([loadCards(), loadStats()]);
        })
        .catch(function (error) { toast(error.message, 'error'); handleAuth(error); });
      return;
    }

    var deleteCardId = target.getAttribute('data-delete-card');
    if (deleteCardId) {
      if (!window.confirm('Delete this link permanently?')) return;
      api('/api/cards/' + encodeURIComponent(deleteCardId), { method: 'DELETE' })
        .then(function () {
          toast('Link deleted.', 'success');
          return Promise.all([loadCards(), loadStats()]);
        })
        .catch(function (error) { toast(error.message, 'error'); handleAuth(error); });
      return;
    }

    var readId = target.getAttribute('data-read');
    if (readId) {
      api('/api/messages/' + encodeURIComponent(readId) + '/read', { method: 'POST' })
        .then(function () { return Promise.all([loadMessages(), loadStats()]); })
        .catch(function (error) { toast(error.message, 'error'); handleAuth(error); });
      return;
    }

    var deleteMessageId = target.getAttribute('data-delete-message');
    if (deleteMessageId) {
      if (!window.confirm('Delete this message?')) return;
      api('/api/messages/' + encodeURIComponent(deleteMessageId), { method: 'DELETE' })
        .then(function () {
          toast('Message deleted.', 'success');
          return Promise.all([loadMessages(), loadStats()]);
        })
        .catch(function (error) { toast(error.message, 'error'); handleAuth(error); });
    }
  }

  /* ---------------- bindings ---------------- */

  function bindLogin() {
    $('#login-form').addEventListener('submit', function (event) {
      event.preventDefault();
      var button = $('#login-submit');
      var password = $('#password').value;
      if (!password) {
        setLoginError('Enter your password.');
        return;
      }
      button.disabled = true;
      button.textContent = 'Signing in…';
      setLoginError('');
      api('/api/login', { method: 'POST', body: { password: password } })
        .then(function (data) {
          state.csrf = data.csrf;
          showApp();
          toast('Welcome back.', 'success');
          return refreshAll();
        })
        .catch(function (error) {
          setLoginError(error.message);
        })
        .then(function () {
          button.disabled = false;
          button.textContent = 'Sign in';
        });
    });
  }

  function bindTabs() {
    $$('.tab').forEach(function (tab) {
      tab.addEventListener('click', function () {
        var name = tab.getAttribute('data-tab');
        $$('.tab').forEach(function (other) {
          other.classList.toggle('is-active', other === tab);
        });
        $$('[data-panel]').forEach(function (panel) {
          panel.hidden = panel.getAttribute('data-panel') !== name;
        });
        if (name === 'messages') loadMessages().catch(handleAuth);
        if (name === 'links') loadCards().catch(handleAuth);
        if (name === 'overview') loadStats().catch(handleAuth);
      });
    });
  }

  function bindProfile() {
    $('#profile-form').addEventListener('submit', saveProfile);
  }

  function bindSend() {
    $('#send-form').addEventListener('submit', sendCard);
  }

  function bindLinks() {
    $('#link-form').addEventListener('submit', createLink);
  }

  function bindMessages() {
    $('#mark-all').addEventListener('click', function () {
      api('/api/messages/read-all', { method: 'POST' })
        .then(function () {
          toast('All messages marked read.', 'success');
          return Promise.all([loadMessages(), loadStats()]);
        })
        .catch(function (error) { toast(error.message, 'error'); handleAuth(error); });
    });
  }

  function bindSecurity() {
    $('#password-form').addEventListener('submit', function (event) {
      event.preventDefault();
      var button = event.target.querySelector('button[type="submit"]');
      var status = $('#password-state');
      status.textContent = '';
      status.className = 'save-state';

      var payload = {
        current: $('#cur-pass').value,
        new: $('#new-pass').value,
        confirm: $('#conf-pass').value
      };

      button.disabled = true;
      api('/api/password', { method: 'POST', body: payload })
        .then(function (data) {
          state.csrf = data.csrf;
          $('#password-form').reset();
          status.textContent = data.message || 'Password updated.';
          status.className = 'save-state is-ok';
          toast('Password updated.', 'success');
        })
        .catch(function (error) {
          status.textContent = error.message;
          status.className = 'save-state is-error';
        })
        .then(function () { button.disabled = false; });
    });

    $('#logout-all').addEventListener('click', function () {
      if (!window.confirm('Sign out of every device, including this one?')) return;
      api('/api/logout-all', { method: 'POST' })
        .then(function () {
          state.csrf = '';
          showLogin();
          toast('Signed out everywhere.', 'success');
        })
        .catch(function (error) { toast(error.message, 'error'); handleAuth(error); });
    });

    $('#logout').addEventListener('click', function () {
      api('/api/logout', { method: 'POST' })
        .catch(function () {})
        .then(function () {
          state.csrf = '';
          showLogin();
          toast('Signed out.', 'success');
        });
    });
  }

  function bindGlobal() {
    document.addEventListener('click', function (event) {
      var text = event.target.closest ? event.target.closest('[data-copy]') : null;
      if (!text) return;
      event.preventDefault();
      copyText(text.getAttribute('data-copy'))
        .then(function () { toast('Link copied.', 'success'); })
        .catch(function () { toast('Could not copy the link.', 'error'); });
    });
    ['sends-body', 'cards-body', 'messages-list'].forEach(function (id) {
      var node = document.getElementById(id);
      if (node) node.addEventListener('click', onListClick);
    });
    var overviewCopy = $('#overview-copy');
    if (overviewCopy) {
      overviewCopy.addEventListener('click', function () {
        if (!state.activeCard) return;
        copyText(state.activeCard.url)
          .then(function () { toast('Link copied.', 'success'); })
          .catch(function () { toast('Could not copy the link.', 'error'); });
      });
    }
    $('#result-copy').addEventListener('click', function () {
      var url = $('#result-url').textContent;
      if (!url) return;
      copyText(url)
        .then(function () { toast('Link copied.', 'success'); })
        .catch(function () { toast('Could not copy the link.', 'error'); });
    });
  }

  document.addEventListener('DOMContentLoaded', function () {
    bindLogin();
    bindTabs();
    bindProfile();
    bindSend();
    bindLinks();
    bindMessages();
    bindSecurity();
    bindGlobal();
    boot();
  });
})();
