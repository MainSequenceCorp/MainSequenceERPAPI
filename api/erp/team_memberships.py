"""Read team membership from either a request identity or a verified Directory User."""


def verified_memberships(identity, configured_teams):
    lookup = getattr(identity, "in_teams", None)
    if lookup is not None:
        return lookup(configured_teams, max_age_seconds=0)
    return {
        str(getattr(team, "uid", team)) for team in identity.organization_teams
    } & configured_teams
