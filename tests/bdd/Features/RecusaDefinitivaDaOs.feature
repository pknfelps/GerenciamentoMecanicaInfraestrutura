# language: pt
@integrated
Funcionalidade: Recusa definitiva do orçamento de uma ordem de serviço

  Cenário: Cliente recusa o orçamento e a OS é encerrada sem cobrança
    Dado um cliente ativo com um veículo vinculado
    E um serviço de 1 hora a R$ 120,00 por hora
    E um material de R$ 30,00 por unidade com saldo disponível

    Quando o mecânico abre uma nova OS para o cliente e o veículo
    E inclui o serviço e 2 unidades do material durante o diagnóstico
    E conclui o diagnóstico
    Então o cliente consulta a mesma OS em "WaitingForApproval"
    E pode consultar a versão do orçamento de R$ 180,00 em BRL
    E a reserva da OS tem as 2 unidades bloqueadas

    Quando o cliente recusa a versão apresentada do orçamento
    Então a OS fica em "Finished" após a liberação da reserva e das 2 unidades
    E o orçamento recusado permanece sem cobrança
