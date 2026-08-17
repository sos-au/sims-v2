import Link from "next/link";

export default function SignUpPage() {
  return (
    <div className="auth-page">
      <div className="auth-card auth-card-centred">
        <div className="auth-heading">
          <h1>SIMS</h1>
          <p>Sevadar Information Management System</p>
        </div>
        <h2 className="auth-card-title">Account creation is managed</h2>
        <p className="auth-card-copy">
          Ask your SIMS administrator to create an account for you. If you
          already have one, sign in with your username and password.
        </p>
        <Link
          className="auth-submit inline-flex items-center justify-center"
          href="/sign-in"
        >
          Go to sign in
        </Link>
      </div>
    </div>
  );
}
