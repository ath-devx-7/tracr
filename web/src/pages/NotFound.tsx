// Any address the app doesn't know.
import { Link } from "react-router-dom";
import { PageHeader } from "../components/ui";

export function NotFound() {
  return (
    <PageHeader
      title="Page not found"
      sub={<>There is no page at this address. Go to the <Link to="/" className="text-ink underline underline-offset-4">overview</Link> or the <Link to="/cases" className="text-ink underline underline-offset-4">case queue</Link>.</>}
    />
  );
}
