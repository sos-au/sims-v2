/** @type {import('next').NextConfig} */
const nextConfig = {
  output: "standalone",
  async redirects() {
    return [
      {
        source: "/seva",
        destination: "/sevadars/assignments",
        permanent: true,
      },
    ];
  },
  experimental: {
    agentUpgrade: "security",
  },
  // The browser calls /api on the page's own origin. In the desktop package the
  // backend always listens on loopback port 8000 beside this server; a server
  // deployment's reverse proxy routes /api to the backend before it reaches here.
  async rewrites() {
    return [
      {
        source: "/api/:path*",
        destination: "http://127.0.0.1:8000/api/:path*",
      },
    ];
  },
};

export default nextConfig;
