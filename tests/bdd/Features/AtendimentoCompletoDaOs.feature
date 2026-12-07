# language: pt
@integrated
Funcionalidade: Atendimento completo de uma ordem de serviço

  Cenário: Cliente aprova o orçamento, paga o reparo e recebe o veículo
    Dado um cliente ativo com um veículo vinculado
    E um serviço de 1 hora a R$ 120,00 por hora
    E um material de R$ 30,00 por unidade com saldo disponível
    E o simulador do Mercado Pago está disponível para a cobrança

    Quando o mecânico abre uma nova OS para o cliente e o veículo
    E inclui o serviço e 2 unidades do material durante o diagnóstico
    E conclui o diagnóstico
    Então o cliente consulta a mesma OS em "WaitingForApproval"
    E pode consultar a versão do orçamento de R$ 180,00 em BRL

    Quando o cliente aprova a versão apresentada do orçamento
    E o mecânico inicia e conclui o reparo
    Então a reserva da OS fica concluída com 2 unidades consumidas
    E o cliente consulta a cobrança de R$ 180,00 em BRL com a OS aguardando pagamento

    Quando o pagamento dessa cobrança é confirmado pelo simulador
    Então o cliente consulta a mesma OS em "WaitingForDelivery"
    E a cobrança consta como paga

    Quando o mecânico registra a entrega do veículo
    Então o cliente consulta a mesma OS em "Delivered"
