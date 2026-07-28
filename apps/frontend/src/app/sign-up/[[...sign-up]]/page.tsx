import Link from "next/link";

export default function SignUpPage() {
  return (
    <div className="flex min-h-screen items-center justify-center bg-slate-50 px-4">
      <div className="w-full max-w-sm rounded-2xl border border-slate-200 bg-white p-8 text-center shadow-sm">
        <div>
          <div className="brand-mark mx-auto mb-4">S</div>
          <h1 className="text-2xl font-bold text-brand-navy">SIMS</h1>
          <p className="mt-1 text-sm text-slate-500">
            Sevadar Information Management System
          </p>
        </div>
        <h2 className="mt-8 text-lg font-semibold text-slate-900">
          Account creation is managed
        </h2>
        <p className="mt-3 text-sm leading-6 text-slate-600">
          Ask your SIMS administrator to create an account for you. If you
          already have one, sign in with your username and password.
        </p>
        <Link
          className="mt-6 inline-flex h-10 items-center justify-center rounded-lg bg-primary px-4 text-sm font-medium text-primary-foreground hover:bg-primary/80"
          href="/sign-in"
        >
          Go to sign in
        </Link>
      </div>
    </div>
  );
}
