// API configuration
// In production (Docker), we use relative URLs so nginx proxies to backend
// In development, we point directly to the backend server

const isDev = import.meta.env.DEV;

export const API_BASE = isDev ? 'http://localhost:8000/api' : '/api';
export const API_ROOT = isDev ? 'http://localhost:8000' : '';
