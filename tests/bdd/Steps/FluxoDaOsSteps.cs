using System.Text.Json;
using Reqnroll;

namespace Mecanica.Bdd;

[Binding]
public sealed class FluxoDaOsSteps(OrderScenario scenario) : IDisposable
{
    private const decimal Total = 180m;
    private const string Currency = "BRL";
    private const int MaterialQuantity = 2;
    private readonly EffectWait wait = new();
    private BddSettings settings = null!;
    private MercadoPagoStub? simulator;
    private string webhookSecret = null!;
    private int initialAmount;
    private int initialReserved;
    private int quoteVersion;
    private Guid chargeId;

    [Given("um cliente ativo com um veículo vinculado")]
    public async Task PrepararClienteAsync()
    {
        if (string.IsNullOrWhiteSpace(Environment.GetEnvironmentVariable("BDD_GATEWAY_URL")))
            Assert.Ignore("Configure BDD_GATEWAY_URL para executar o cenário integrado.");
        settings = BddSettings.FromEnvironment();
        scenario.Start(settings, new HttpClient(new HttpClientHandler { AllowAutoRedirect = false, UseCookies = false }));

        var customer = await scenario.Gateway.ReadCustomerAsync();
        var vehicle = await scenario.Gateway.ReadVehicleAsync();
        var customerDocument = customer.GetProperty("document").GetString();
        Assert.Multiple(() =>
        {
            Assert.That(customer.GetProperty("status").GetString(), Is.EqualTo("Active"));
            Assert.That(!string.IsNullOrWhiteSpace(customerDocument) &&
                vehicle.GetProperty("customerDocument").GetString() == customerDocument, Is.True,
                "O veículo de teste deve pertencer ao cliente configurado.");
        });
    }

    [Given("um serviço de 1 hora a R$ 120,00 por hora")]
    public async Task ConferirServicoAsync()
    {
        var service = await scenario.Gateway.ReadServiceAsync();
        Assert.Multiple(() =>
        {
            Assert.That(service.GetProperty("hours").GetDecimal(), Is.EqualTo(1m));
            Assert.That(service.GetProperty("pricePerHour").GetDecimal(), Is.EqualTo(120m));
        });
    }

    [Given("um material de R$ 30,00 por unidade com saldo disponível")]
    public async Task ConferirMaterialAsync()
    {
        var material = await scenario.Gateway.ReadMaterialAsync();
        initialAmount = material.GetProperty("amount").GetInt32();
        initialReserved = material.GetProperty("reservedAmount").GetInt32();
        Assert.Multiple(() =>
        {
            Assert.That(material.GetProperty("price").GetDecimal(), Is.EqualTo(30m));
            Assert.That(initialAmount, Is.GreaterThanOrEqualTo(MaterialQuantity));
        });
    }

    [Given("o simulador do Mercado Pago está disponível para a cobrança")]
    public void PrepararSimulador()
    {
        var providerToken = RequiredEnvironment("BDD_MERCADO_PAGO_TOKEN");
        webhookSecret = RequiredEnvironment("BDD_MERCADO_PAGO_WEBHOOK_SECRET");
        var listenUrl = RequiredEnvironment("BDD_MERCADO_PAGO_LISTEN_URL");
        simulator = new MercadoPagoStub(providerToken, listenUrl);
    }

    [When("inclui o serviço e 2 unidades do material durante o diagnóstico")]
    public async Task DiagnosticarAsync()
    {
        await scenario.Gateway.StartDiagnosisAsync(scenario.OrderId);
        await scenario.Gateway.AddServiceAsync(scenario.OrderId);
        await scenario.Gateway.AddMaterialAsync(scenario.OrderId, MaterialQuantity);
    }

    [When("conclui o diagnóstico")]
    public Task ConcluirDiagnosticoAsync() => scenario.Gateway.CompleteDiagnosisAsync(scenario.OrderId);

    [Then("pode consultar a versão do orçamento de R$ 180,00 em BRL")]
    public async Task ConsultarOrcamentoAsync()
    {
        var id = scenario.OrderId;
        var financial = await wait.UntilAsync(id, "orçamento aguardando decisão",
            token => scenario.Gateway.ReadPaymentDetailsAsync(id, token),
            result => Status(result.GetProperty("quote")) == "AWAITING_DECISION",
            result => $"orçamento={Status(result.GetProperty("quote")) ?? "ausente"}");
        var quote = financial.GetProperty("quote");
        quoteVersion = quote.GetProperty("version").GetInt32();
        var items = quote.GetProperty("items").EnumerateArray().Select(item => (
            Type: item.GetProperty("type").GetString(),
            Quantity: item.GetProperty("quantity").GetInt32(),
            UnitPrice: item.GetProperty("unit_price").GetDecimal(),
            Subtotal: item.GetProperty("subtotal").GetDecimal())).ToArray();

        Assert.Multiple(() =>
        {
            Assert.That(quoteVersion, Is.Positive);
            Assert.That(quote.GetProperty("total").GetDecimal(), Is.EqualTo(Total));
            Assert.That(quote.GetProperty("currency").GetString(), Is.EqualTo(Currency));
            Assert.That(items, Is.EquivalentTo(new[] { ("SERVICE", 1, 120m, 120m), ("MATERIAL", 2, 30m, 60m) }));
            Assert.That(financial.GetProperty("charge").ValueKind, Is.EqualTo(JsonValueKind.Null));
        });
        TestContext.Out.WriteLine($"order_id={id:D} | orçamento v{quoteVersion} | {Total} {Currency}");
    }

    [When("o cliente aprova a versão apresentada do orçamento")]
    public Task AprovarAsync() => scenario.Gateway.DecideQuoteAsync(scenario.OrderId, quoteVersion, approved: true);

    [When("o mecânico inicia e conclui o reparo")]
    public async Task RepararAsync()
    {
        await scenario.WaitForStatusAsync("WaitingForExecution", GatewayProfile.Mechanic);
        await scenario.Gateway.StartExecutionAsync(scenario.OrderId);
        await scenario.Gateway.CompleteExecutionAsync(scenario.OrderId);
    }

    [Then("a reserva da OS fica concluída com 2 unidades consumidas")]
    public async Task ConferirConsumoAsync()
    {
        var id = scenario.OrderId;
        var reservation = await wait.UntilAsync(id, "reserva COMPLETED",
            token => ConsultarReservaAsync(token),
            result => Status(result) == "COMPLETED", result => Status(result) ?? "reserva indisponível");
        await ConferirReservaESaldoAsync(reservation, initialAmount - MaterialQuantity, initialReserved);
        TestContext.Out.WriteLine($"order_id={id:D} | reserva=COMPLETED | consumidas={MaterialQuantity}");
    }

    [Then("o cliente consulta a cobrança de R$ 180,00 em BRL com a OS aguardando pagamento")]
    public async Task ConsultarCobrancaAsync()
    {
        var id = scenario.OrderId;
        var observed = await wait.UntilAsync(id, "WaitingForPayment com cobrança PENDING",
            async token => (
                Status: await scenario.Gateway.ReadStatusAsync(id, GatewayProfile.Customer, token),
                Financial: await scenario.Gateway.ReadPaymentDetailsAsync(id, token)),
            result => result.Status == "WaitingForPayment" && Status(result.Financial.GetProperty("charge")) == "PENDING",
            result => $"OS={result.Status}, cobrança={Status(result.Financial.GetProperty("charge")) ?? "ausente"}");
        var charge = observed.Financial.GetProperty("charge");
        chargeId = charge.GetProperty("charge_id").GetGuid();
        Assert.Multiple(() =>
        {
            Assert.That(chargeId, Is.Not.EqualTo(Guid.Empty));
            Assert.That(charge.GetProperty("quote_version").GetInt32(), Is.EqualTo(quoteVersion));
            Assert.That(charge.GetProperty("amount").GetDecimal(), Is.EqualTo(Total));
            Assert.That(charge.GetProperty("currency").GetString(), Is.EqualTo(Currency));
            Assert.That(observed.Financial.GetProperty("payment").ValueKind, Is.EqualTo(JsonValueKind.Null));
        });
        TestContext.Out.WriteLine($"order_id={id:D} | status={observed.Status} | cobrança={chargeId:D} | {Total} {Currency}");
    }

    [When("o pagamento dessa cobrança é confirmado pelo simulador")]
    public Task ConfirmarPagamentoAsync() =>
        simulator!.ConfirmAsync(chargeId, Total, Currency, scenario.Http, webhookSecret);

    [Then("a cobrança consta como paga")]
    public async Task ConferirPagamentoAsync()
    {
        var id = scenario.OrderId;
        var financial = await wait.UntilAsync(id, "cobrança PAID e pagamento APPROVED",
            token => scenario.Gateway.ReadPaymentDetailsAsync(id, token),
            result => Status(result.GetProperty("charge")) == "PAID" && Status(result.GetProperty("payment")) == "APPROVED",
            result => $"cobrança={Status(result.GetProperty("charge"))}, pagamento={Status(result.GetProperty("payment")) ?? "ausente"}");
        Assert.That(financial.GetProperty("charge").GetProperty("charge_id").GetGuid(), Is.EqualTo(chargeId));
        TestContext.Out.WriteLine($"order_id={id:D} | cobrança={chargeId:D} | pagamento=APPROVED");
    }

    [When("o mecânico registra a entrega do veículo")]
    public Task RegistrarEntregaAsync() => scenario.Gateway.DeliverAsync(scenario.OrderId);

    [Then("a reserva da OS tem as 2 unidades bloqueadas")]
    public async Task ConferirBloqueioAsync()
    {
        var reservation = await ConsultarReservaAsync();
        Assert.That(Status(reservation), Is.EqualTo("LOCKED"), $"order_id={scenario.OrderId:D}");
        await ConferirReservaESaldoAsync(reservation, initialAmount - MaterialQuantity, initialReserved + MaterialQuantity);
        TestContext.Out.WriteLine($"order_id={scenario.OrderId:D} | reserva=LOCKED | reservadas={MaterialQuantity}");
    }

    [When("o cliente recusa a versão apresentada do orçamento")]
    public Task RecusarAsync() => scenario.Gateway.DecideQuoteAsync(scenario.OrderId, quoteVersion, approved: false);

    [Then("a OS fica em {string} após a liberação da reserva e das 2 unidades")]
    public async Task ConferirEncerramentoAsync(string expectedStatus)
    {
        var id = scenario.OrderId;
        var observed = await wait.UntilAsync(id, $"reserva RELEASED e OS {expectedStatus}",
            async token =>
            {
                // Read the reservation after the OS to avoid comparing against an older reservation state.
                var orderStatus = await scenario.Gateway.ReadStatusAsync(id, GatewayProfile.Customer, token);
                var reservation = await ConsultarReservaAsync(token);
                var reservationStatus = Status(reservation);
                if (orderStatus == expectedStatus && reservationStatus is not null)
                    Assert.That(reservationStatus, Is.EqualTo("RELEASED"), $"order_id={id:D} | A OS foi encerrada antes da liberação.");
                return (OrderStatus: orderStatus, Reservation: reservation, ReservationStatus: reservationStatus);
            },
            result => result.OrderStatus == expectedStatus && result.ReservationStatus == "RELEASED",
            result => $"OS={result.OrderStatus}, reserva={result.ReservationStatus ?? "indisponível"}");

        await ConferirReservaESaldoAsync(observed.Reservation, initialAmount, initialReserved);
        TestContext.Out.WriteLine($"order_id={id:D} | status={observed.OrderStatus} | reserva=RELEASED | liberadas={MaterialQuantity}");
    }

    [Then("o orçamento recusado permanece sem cobrança")]
    public async Task ConferirAusenciaDeCobrancaAsync()
    {
        var id = scenario.OrderId;
        var financial = await scenario.Gateway.ReadPaymentDetailsAsync(id);
        var quote = financial.GetProperty("quote");
        Assert.Multiple(() =>
        {
            Assert.That(Status(quote), Is.EqualTo("REJECTED"));
            Assert.That(quote.GetProperty("version").GetInt32(), Is.EqualTo(quoteVersion));
            Assert.That(financial.GetProperty("charge").ValueKind, Is.EqualTo(JsonValueKind.Null));
        });
        TestContext.Out.WriteLine($"order_id={id:D} | orçamento v{quoteVersion}=REJECTED | charge=null");
    }

    public void Dispose() => simulator?.Dispose();

    private async Task<JsonElement> ConsultarReservaAsync(CancellationToken token = default) =>
        (await scenario.Gateway.ReadDetailsAsync(scenario.OrderId, token)).GetProperty("reservation");

    private async Task ConferirReservaESaldoAsync(JsonElement reservation, int expectedAvailable, int expectedReserved)
    {
        var materials = reservation.GetProperty("materials").EnumerateArray().ToArray();
        var stock = await scenario.Gateway.ReadMaterialAsync();

        Assert.Multiple(() =>
        {
            Assert.That(materials, Has.Length.EqualTo(1));
            Assert.That(materials.Select(item => item.GetProperty("material_id").GetGuid()),
                Is.EquivalentTo(new[] { settings.Seed.MaterialId }));
            Assert.That(materials.Select(item => item.GetProperty("quantity").GetInt32()),
                Is.EquivalentTo(new[] { MaterialQuantity }));
            Assert.That(stock.GetProperty("amount").GetInt32(), Is.EqualTo(expectedAvailable));
            Assert.That(stock.GetProperty("reservedAmount").GetInt32(), Is.EqualTo(expectedReserved));
        });
    }

    private static string? Status(JsonElement element) =>
        element.ValueKind == JsonValueKind.Object ? element.GetProperty("status").GetString() : null;

    private static string RequiredEnvironment(string name) =>
        Environment.GetEnvironmentVariable(name) is { Length: > 0 } value && !string.IsNullOrWhiteSpace(value)
            ? value
            : throw new InvalidOperationException($"Configure {name} para o simulador do Mercado Pago.");
}
