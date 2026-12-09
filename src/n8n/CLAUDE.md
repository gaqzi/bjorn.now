# n8n workflow

`bjorn.now-feed-distribution.json` is a snapshot of the workflow on the
n8n server. The expressions in its nodes come from functions in
`src/js/n8n.copies.js` (tested in `n8n.copies.test.js`), which
`src/js/update_n8n_workflow.js` fills in by node ID.

## Updating

Run everything from `src/n8n`; the scripts use relative paths.

1. `./get-workflow > bjorn.now-feed-distribution.json` to start from the
   server's version. `update-workflow` refuses a file whose `versionId`
   differs from the server's.
2. `./create-update` writes `workflow.json` with the expressions filled in.
3. `./update-workflow workflow.json` uploads it and stores the server's
   response as the new snapshot. Check the snapshot's diff, commit it and
   delete `workflow.json`.

## Adding nodes

The updater only fills in nodes that are on the server. Adding a node in
the local snapshot alone is lost on the next `get-workflow`. To add nodes
from code:

1. Write a pure function in `src/js` that adds the nodes and their
   connections when they're missing and returns the workflow unchanged
   when they're there, with tests. Give the nodes fixed IDs.
2. Call it on the parsed workflow in `update_n8n_workflow.js` before the
   expressions are filled in, and add the new node IDs to its switch.
3. Upload, then `get-workflow` and check the nodes are on the server.
4. Remove the function, its tests and its call: the nodes now come from
   the server. Keep the node IDs in the updater's switch.

Check new nodes in the n8n editor after uploading: their JSON shape is
written without an export to compare against.

## Settings

The API's PUT rejects settings keys outside its schema, even ones its own
GET returns. `update-workflow` sends only the keys it lists. After
upgrading n8n, compare that list with the settings properties in
`$N8N_HOST/api/v1/openapi.yml`.
