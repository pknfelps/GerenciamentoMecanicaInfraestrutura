# language: pt
@local
Funcionalidade: Preparação de uma nova ordem de serviço

  Cenário: O cliente acompanha a ordem aberta pelo mecânico
    Dado um Gateway simulado com um cliente ativo e um veículo vinculado
    Quando o mecânico abre uma nova OS para o cliente e o veículo
    Então o cliente consulta a mesma OS em "Received"
