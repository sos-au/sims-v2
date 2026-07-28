import { SignUp } from "@clerk/nextjs";

export default function SignUpPage() {
  return (
    <div className="flex min-h-screen items-center justify-center bg-slate-50">
      <div className="flex flex-col items-center gap-6">
        <div className="text-center">
          <h1 className="text-2xl font-bold text-brand-navy">SIMS</h1>
          <p className="text-sm text-slate-500 mt-1">
            Seva Information Management System
          </p>
        </div>
        <SignUp />
      </div>
    </div>
  );
}
