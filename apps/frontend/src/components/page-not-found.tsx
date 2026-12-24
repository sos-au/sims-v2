import Link from "next/link";

/**
 * The same screen for an address that does not exist and for a screen the user
 * may not open, so that it never tells someone without access that the screen is
 * there.
 */
export function PageNotFound() {
  return (
    <div className="page fade-in page-not-found">
      <h1 className="title">Page not found</h1>
      <p className="subtitle">Check the address, or go to the home page.</p>
      <Link href="/" className="btn btn-primary">
        Go to the home page
      </Link>
    </div>
  );
}
