# language: pt
@local
Funcionalidade: Confirmação de cobrança com o Mercado Pago simulado

  Cenário: A order quitada mantém sua identificação e seus valores
    Dado que o simulador criou uma order para uma cobrança de R$ 180,00 em BRL
    Quando a cobrança simulada é confirmada pelo webhook
    Então a mesma order está quitada em R$ 180,00 em BRL
