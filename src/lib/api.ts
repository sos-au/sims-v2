import axios from 'axios'

const api = axios.create({
  baseURL: process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000',
  headers: {
    'Content-Type': 'application/json',
  },
})

// Inject Clerk auth token on every request
api.interceptors.request.use(async (config) => {
  // getToken is available in client components via useAuth hook
  // For server-side, token injection is done separately
  const tokenGetter = (window as typeof window & { __clerkGetToken?: () => Promise<string | null> }).__clerkGetToken
  if (tokenGetter) {
    const token = await tokenGetter()
    if (token) {
      config.headers.Authorization = `Bearer ${token}`
    }
  }
  return config
})

export default api
