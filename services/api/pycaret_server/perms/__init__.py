"""Resource-level permissions: owner / editors / viewers on top of workspace roles.

Workspace roles (``authz``) answer "may this member do this kind of thing in the
workspace"; this package answers "may this member touch *this* dashboard / query /
pivot / semantic model / agent / workflow / notebook / dataset". The two never
disagree in the permissive direction: a grant never gives more than the member's
workspace role allows (a viewer granted ``editor`` still only views), and a resource
nobody restricted behaves exactly as before (the whole workspace, by role).
"""
