const API = import.meta.env.VITE_API_URL || 'http://localhost:8000';
export const apiBase = API;
export function getToken(){ return localStorage.getItem('krikbuzz-token') || ''; }
export async function request<T>(path:string, init:RequestInit={}):Promise<T>{
  const headers = new Headers(init.headers);
  if(init.body) headers.set('Content-Type','application/json');
  const token=getToken(); if(token) headers.set('Authorization',`Bearer ${token}`);
  const response=await fetch(`${API}${path}`,{...init,headers});
  const body=await response.json().catch(()=>({detail:'Unexpected server response'}));
  if(!response.ok) throw new Error(body.detail || `Request failed (${response.status})`);
  return body as T;
}
