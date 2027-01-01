// Local VM API client (replaces Supabase).
async function req(path, options = {}) {
  const token = localStorage.getItem('kc_admin_token') || '';
  const res = await fetch(path, {
    ...options,
    headers: {
      ...(options.body && !(options.body instanceof FormData)
        ? { 'Content-Type': 'application/json' }
        : {}),
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...(options.headers || {}),
    },
  });
  let data = null;
  try { data = await res.json(); } catch { /* empty */ }
  if (!res.ok) throw new Error((data && data.error) || `Request failed (${res.status})`);
  return data;
}

export const api = {
  projects: () => req('/api/projects'),
  services: () => req('/api/services'),
  sendInquiry: (form) => req('/api/inquiries', { method: 'POST', body: JSON.stringify(form) }),
  adminStatus: () => req('/api/admin/status'),
  setup: (password) => req('/api/admin/setup', { method: 'POST', body: JSON.stringify({ password }) }),
  login: async (password) => {
    const { token } = await req('/api/admin/login', { method: 'POST', body: JSON.stringify({ password }) });
    localStorage.setItem('kc_admin_token', token);
    return token;
  },
  logout: () => localStorage.removeItem('kc_admin_token'),
  savedToken: () => localStorage.getItem('kc_admin_token') || '',
  inquiries: () => req('/api/admin/inquiries'),
  addProject: (p) => req('/api/admin/projects', { method: 'POST', body: JSON.stringify(p) }),
  updateProject: (id, p) => req(`/api/admin/projects/${id}`, { method: 'PUT', body: JSON.stringify(p) }),
  deleteProject: (id) => req(`/api/admin/projects/${id}`, { method: 'DELETE' }),
  deleteInquiry: (id) => req(`/api/admin/inquiries/${id}`, { method: 'DELETE' }),
  changePassword: (current, next) =>
    req('/api/admin/change-password', { method: 'POST', body: JSON.stringify({ current, next }) }),
  upload: (file) => {
    const fd = new FormData();
    fd.append('file', file);
    return req('/api/admin/upload', { method: 'POST', body: fd });
  },
};
