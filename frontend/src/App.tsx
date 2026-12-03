import { Navigate, Route, Routes, useParams } from "react-router-dom";
import { Layout } from "./components/Layout";
import { EmptyState } from "./components/ui";
import { Home } from "./views/Home";
import { Pipeline } from "./views/Pipeline";
import { SourceExplorer } from "./views/SourceExplorer";
import { Vulnerabilities } from "./views/Vulnerabilities";
import { Dna } from "./views/Dna";
import { Specs } from "./views/Specs";
import { Compare } from "./views/Compare";
import { Verification } from "./views/Verification";
import { Counterexamples } from "./views/Counterexamples";
import { Repairs } from "./views/Repairs";
import { Report } from "./views/Report";

function JobIndex() {
  const { id } = useParams();
  return <Navigate to={`/jobs/${id}/pipeline`} replace />;
}

export function App() {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<Home />} />
        <Route path="jobs/:id" element={<JobIndex />} />
        <Route path="jobs/:id/pipeline" element={<Pipeline />} />
        <Route path="jobs/:id/source" element={<SourceExplorer />} />
        <Route path="jobs/:id/vulnerabilities" element={<Vulnerabilities />} />
        <Route path="jobs/:id/dna" element={<Dna />} />
        <Route path="jobs/:id/specs" element={<Specs />} />
        <Route path="jobs/:id/compare" element={<Compare />} />
        <Route path="jobs/:id/verification" element={<Verification />} />
        <Route path="jobs/:id/counterexamples" element={<Counterexamples />} />
        <Route path="jobs/:id/repairs" element={<Repairs />} />
        <Route path="jobs/:id/report" element={<Report />} />
        <Route path="*" element={<EmptyState title="Page not found" />} />
      </Route>
    </Routes>
  );
}
