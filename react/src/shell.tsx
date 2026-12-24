import "./style.css";
import { createRoot } from "react-dom/client";
import { Application } from "./runtime.js";
import { SessionGate } from "./session.js";
import routes from "./generated/endpoints.js";

const root = createRoot(document.getElementById("root")!);
if (location.pathname === "/builder") {
  import("./builder/editor.js")
    .then(({ Editor }) =>
      root.render(
        <SessionGate endpoint={routes.api}>
          {(connection) => <Editor connection={connection} />}
        </SessionGate>,
      ),
    )
    .catch(() =>
      root.render(
        <main className="pysurface" role="alert">
          The editor could not load. Check your connection and sign-in.{" "}
          <button onClick={() => location.reload()}>Reload</button>
        </main>,
      ),
    );
} else root.render(<Application />);
