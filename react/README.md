# @pysurface/react

Import `Application` and `usePySurface` from `@pysurface/react` and load `@pysurface/react/style.css`. Call the hook inside an application descendant to access the current manifest, selection and transport.

The renderer consumes PySurface protocol 5. Install the packaged tarball with React and React DOM. The packaged Python host already includes both assets.

`Application` reads the same-origin API at `/api/pysurface`. Use `endpoint` for a different prefix. The default transport reads the session from the matching Python host and pins requests to that scope. A session change clears the mounted application. For a custom transport the host owns authentication and must change the non-secret `scope` prop when the principal, permissions or workspace change. A stable `Transport` can supply reads, commands, queries and subscriptions. `withReplica` delegates snapshots and live updates to a browser store. The optional `extension` component handles application-owned tagged extension nodes.

The visual builder is a separate lazy-loaded part of the Python host. It reads the same generated metadata and uses the same renderer. The JS library does not grant access to a filesystem.

Markdown, graphs, boards and change views load on demand. Keep dynamic imports enabled in the consuming bundler. The Python host build measures startup and total JavaScript separately. Library consumers should measure the output of their own application.
