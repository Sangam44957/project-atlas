# Engineering Black Box

Read the [ATLAS-6R shift handover](handover.md) for current limits, corrections to the seven shift records, relevant files and next steps.

Update `handover.md` directly. Cite the original record and the source, scenario or trace that supports each correction. Keep pending work separate from verified results.

The dashboard preview and the CLI read the same file through [store.js](store.js). To find a topic from the repository root, run

```sh
node --input-type=module -e "import { queryEntries } from './candidate/black-box/store.js'; console.log((await queryEntries('GRIPPER_SLIP_FAULT')).entries)"
```
