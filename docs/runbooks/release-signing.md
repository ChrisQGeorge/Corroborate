# Signed images and SBOMs

Status: written, never run. `.github/workflows/release-sign.yml` cannot run until a registry is chosen
([OD-17](../design/OPEN-DECISIONS.md)). No image is published or signed, and no deployment verifies signatures.

To enable it, after the decision:

1. Set the repository variable `IMAGE_REGISTRY` to the registry and namespace, lower case (for example
   `ghcr.io/<owner>`).
2. For a registry other than `ghcr.io`, add the secrets `REGISTRY_USER` and `REGISTRY_TOKEN`.
3. Run the workflow by hand from `staging` or `main`.

Keyless signing records the repository, workflow and commit in the public Sigstore transparency log.

The deploy step still to be written must verify before it starts an image:

    cosign verify --certificate-identity https://github.com/<owner>/<repo>/.github/workflows/release-sign.yml@refs/heads/main \
      --certificate-oidc-issuer https://token.actions.githubusercontent.com <image>@<digest>
