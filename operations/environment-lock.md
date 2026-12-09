# Trava operacional por ambiente

Hom e Prd usam os objetos `locks/hom.json` e `locks/prd.json` no bucket persistente de artefatos. A aquisição usa `If-None-Match: *`. Quem encontrar a trava recebe o link da execução detentora antes da primeira alteração no ambiente. A liberação usa `If-Match` com o ETag recebido na aquisição. Cada aquisição tem um UUID próprio, inclusive em uma retomada com as mesmas revisões.

O deploy reutilizável adquire a trava quando executado avulso e a libera após confirmar o rollout e publicar o registro. Em caso de falha ou cancelamento após a aquisição, a trava fica disponível para recuperação pelo operador. Quando recebe o input `environment_lock`, o deploy valida a operação e a revisão fixada para seu componente. A liberação fica a cargo do workflow que adquiriu a trava.

## Uso pelo coordenador

1. Adquira a trava antes da primeira alteração com `acquire --operation provision` ou `acquire --operation destroy`. Informe o link da execução do GitHub Actions e o objeto JSON com os SHAs selecionados, indexados pelo nome do componente.
2. Registre o recibo JSON junto da execução e passe esse mesmo recibo aos filhos. Use `verify --receipt "$receipt"` antes da primeira alteração do filho. Para deploy, valide também o componente e o SHA com `--require-revision COMPONENTE SHA`.
3. Após todas as execuções iniciadas chegarem ao fim e as operações correspondentes na AWS terminarem, chame `release --receipt "$receipt"`. Use o recibo adquirido por aquela execução. Se a coordenação perder a confirmação de uma etapa, mantenha a trava para a recuperação manual.

## Recuperação depois de uma interrupção

Use uma sessão autorizada da AWS para o ambiente, com a AWS CLI que oferece `put-object --if-none-match` e `delete-object --if-match`. Substitua `hom` por `prd` nos dois comandos quando a interrupção for em produção.

```bash
receipt="$(python3 operations/environment_lock.py --environment hom inspect)"
jq '{operation_id, run_url, revisions, acquired_at, etag}' <<< "$receipt"
```

1. Abra a execução de `run_url`. Confira que o detentor e todas as execuções chamadas terminaram. Em caso de cancelamento, confira ainda as operações que podem continuar na AWS, como Terraform, CloudFormation e rollout do EKS. Preserve a trava enquanto houver atividade ou dúvida.
2. Registre os SHAs de `revisions` e as etapas concluídas. Confirme o estado dos recursos e os registros de execução. Uma etapa com resultado incerto precisa ter o estado conferido antes da retomada.
3. Libere com o recibo que foi conferido.

```bash
python3 operations/environment_lock.py --environment hom release --receipt "$receipt"
```

4. Retome com os mesmos SHAs e adquira uma nova trava. Execute apenas as etapas cujo estado confirmado ainda não cumpre as condições esperadas. Se o ETag mudar entre a inspeção e a liberação, verifique a operação atual antes de qualquer nova tentativa.

[Escrita condicional no S3](https://docs.aws.amazon.com/AmazonS3/latest/userguide/conditional-writes.html) · [Remoção condicional no S3](https://docs.aws.amazon.com/AmazonS3/latest/userguide/conditional-deletes.html)
