# GodRender workflow execution policy

Main is a publication branch, not an execution trigger. All workflows on main require explicit workflow_dispatch. A push, merge, or pull request must not launch media generation, rendering, inference, or verification. Synthetic specialist fixtures require an explicit fixture input. Ordinary production dispatch retains the existing source and commit validation. Dedicated integration branches may run scoped non-render contract checks; no automatic media production. Do not reintroduce main push, pull_request, schedule, or other implicit triggers.
