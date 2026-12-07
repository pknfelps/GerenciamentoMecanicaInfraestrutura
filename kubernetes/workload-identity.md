# Identidade entre serviços

Cada serviço receptor chama o TokenReview do Kubernetes em `https://kubernetes.default.svc`, pela porta padrão de HTTPS. O manifesto `token-review-rbac.yaml` concede somente `create` sobre `tokenreviews` às quatro identidades receptoras. Os nomes abaixo correspondem ao par namespace e ServiceAccount usado nas políticas dos serviços.

| Receptor | ServiceAccount | Audiência do token enviado pelos chamadores |
| --- | --- | --- |
| Atendimento | `atendimento/atendimento` | `mecanica:atendimento` |
| OS | `os/os` | `mecanica:os` |
| Catálogo e Estoque | `catalogo-estoque/catalogo-estoque` | `mecanica:catalogo-estoque` |
| Pagamento | `pagamento/pagamento` | `mecanica:pagamento` |

O Compositor usa `compositor/compositor`. Cada Deployment que faz chamadas monta um token projetado por destino. Por exemplo, OS usa a projeção abaixo para Catálogo e Estoque. Use `serviceAccountName: os` no Pod e monte o volume somente para leitura no contêiner.

A associação EKS Pod Identity de `compositor/compositor` permite ao runtime ler o Secret JWT do ambiente. As quatro consultas de negócio usam os tokens Kubernetes projetados para os respectivos destinatários.

```yaml
volumes:
  - name: catalogo-estoque-token
    projected:
      sources:
        - serviceAccountToken:
            audience: mecanica:catalogo-estoque
            expirationSeconds: 600
            path: token
```

Projete as outras audiências com o mesmo padrão. Para o Compositor, configure os caminhos em `ReadServices:ServiceAccountTokens:Orders`, `ReadServices:ServiceAccountTokens:Attendance`, `ReadServices:ServiceAccountTokens:CatalogStock` e `ReadServices:ServiceAccountTokens:Payment`. Para a chamada OS → Atendimento, configure `Attendance:ServiceAccountTokenFile`.

Cada receptor usa uma credencial separada, destinada à API do Kubernetes, para fazer o TokenReview. Por padrão os serviços leem `/var/run/secrets/kubernetes.io/serviceaccount/token` e `/var/run/secrets/kubernetes.io/serviceaccount/ca.crt`. Em Pods com montagem automática desabilitada, projete o token do revisor com a audiência padrão da API do Kubernetes, monte a CA de `kube-root-ca.crt` e informe os caminhos em `WorkloadIdentity:ReviewerTokenFile` e `WorkloadIdentity:CaFile`. O token recebido do chamador vai no corpo de TokenReview, e o token do revisor autentica essa chamada com a API do Kubernetes.

Os receptores exigem a audiência esperada e autorizam o nome completo da ServiceAccount verificada conforme a operação. O Compositor consulta os quatro serviços, OS lê os cadastros de cliente e veículo e ajusta ou bloqueia reservas, e Pagamento lê reservas, titularidade na OS e cadastro do cliente. As leituras existentes de Atendimento aceitam ServiceAccounts para consultas individuais permitidas e conservam os filtros existentes para o mecânico. Os contratos HTTP e os Deployments usam essas regras à medida que forem implementados.

Para inspecionar o RBAC da base localmente, execute `kubectl kustomize kubernetes`. No ambiente, verifique a permissão com `kubectl auth can-i create tokenreviews.authentication.k8s.io --as=system:serviceaccount:os:os`. Repita para os demais receptores. A ServiceAccount do Compositor recebe resposta negativa.
