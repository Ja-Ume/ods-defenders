/* ODS Defenders - cliente para el backend propio (sin servicios externos). */
(function () {
  'use strict';

  const API = '/api';
  const TOKEN_KEY = 'odsd_server_token';
  let token = localStorage.getItem(TOKEN_KEY) || '';
  let currentSession = null;
  let currentProfile = null;

  function headers(extra) {
    const result = Object.assign({ 'Content-Type': 'application/json' }, extra || {});
    if (token) result.Authorization = 'Bearer ' + token;
    return result;
  }
  async function request(path, options) {
    let response;
    try {
      response = await fetch(API + path, Object.assign({
        method: 'GET', headers: headers(), cache: 'no-store', credentials: 'same-origin'
      }, options || {}));
    } catch (error) {
      throw new Error('No se pudo conectar con el servidor. Comprueba que ODS Defenders está iniciado y vuelve a intentarlo.');
    }
    let data = {};
    try { data = await response.json(); } catch (_) {}
    if (!response.ok) throw new Error(data.error || ('Error del servidor (' + response.status + ').'));
    return data;
  }
  function applyAuth(data) {
    token = data.token || '';
    if (token) localStorage.setItem(TOKEN_KEY, token);
    currentProfile = data.profile || null;
    currentSession = data.user ? { user: data.user } : null;
    return currentProfile;
  }
  async function initialize() {
    try {
      await request('/health');
      if (!token) return { configured: true, session: null };
      try {
        const data = await request('/me');
        currentProfile = data.profile;
        currentSession = { user: data.user };
        return { configured: true, session: currentSession };
      } catch (error) {
        if (/sesión|token|autentic/i.test(error.message)) {
          token = ''; localStorage.removeItem(TOKEN_KEY); currentSession = null; currentProfile = null;
          return { configured: true, session: null, error: 'Tu sesión ha caducado. Inicia sesión de nuevo.' };
        }
        throw error;
      }
    } catch (error) {
      return { configured: true, session: null, error: error.message };
    }
  }
  async function register(username, password) {
    const data = await request('/register', { method: 'POST', body: JSON.stringify({ username, password }) });
    applyAuth(data);
    return currentProfile;
  }
  async function login(username, password) {
    const data = await request('/login', { method: 'POST', body: JSON.stringify({ username, password }) });
    applyAuth(data);
    return currentProfile;
  }
  async function logout() {
    try { if (token) await request('/logout', { method: 'POST', body: '{}' }); }
    finally {
      token = ''; currentSession = null; currentProfile = null;
      localStorage.removeItem(TOKEN_KEY);
    }
  }
  async function loadProfile() {
    const data = await request('/me');
    currentSession = { user: data.user };
    currentProfile = data.profile;
    return currentProfile;
  }
  async function startMatch(mapId, difficulty, mode) {
    const data = await request('/matches/start', { method: 'POST', body: JSON.stringify({ map_id: mapId, difficulty, mode }) });
    return data.match_id;
  }
  async function recordRound(matchId, round) {
    return request('/matches/round', { method: 'POST', body: JSON.stringify({ match_id: matchId, round }) });
  }
  async function finishMatch(matchId, won) {
    const result = await request('/matches/finish', { method: 'POST', body: JSON.stringify({ match_id: matchId, won: !!won }) });
    currentProfile = await loadProfile();
    return result;
  }
  async function saveMedal(medalKey) {
    const data = await request('/medals', { method: 'POST', body: JSON.stringify({ medal_key: medalKey }) });
    currentProfile = data.profile;
    return currentProfile;
  }
  async function getLeaderboard(limit) {
    const data = await request('/leaderboard?limit=' + encodeURIComponent(Math.max(1, Math.min(100, Number(limit) || 50))));
    return data.rows || [];
  }
  function subscribeLeaderboard() { /* Se actualiza con polling en la pantalla de ranking. */ }
  function unsubscribeLeaderboard() {}
  function isConfigured() { return true; }
  function username() { return currentProfile && currentProfile.username; }
  function profile() { return currentProfile; }
  function session() { return currentSession; }

  window.Cloud = {
    initialize, register, login, logout, loadProfile, startMatch, recordRound, finishMatch,
    saveMedal, getLeaderboard, subscribeLeaderboard, unsubscribeLeaderboard,
    isConfigured, username, profile, session
  };
})();
