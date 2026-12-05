using System.Net;
using System.Net.Http.Json;
using System.Text.Json;
using Reqnroll;

namespace Mecanica.Bdd;

[Binding]
public sealed class AberturaDaOsSteps(OrderScenario scenario)
{
    [Given("um Gateway simulado com um cliente ativo e um veículo vinculado")]
    public void ConfigurarGatewaySimulado()
    {
        var config = TestGateway.Settings();
        var openedOrderId = Guid.NewGuid();
        var gateway = new TestGateway(async (request, cancellationToken) =>
        {
            if (request.Method == HttpMethod.Post)
            {
                Assert.That(request.RequestUri!.AbsolutePath, Is.EqualTo("/hom/Orders"));
                Assert.That(request.Headers.Authorization?.Parameter, Is.EqualTo("local-mechanic"));
                var body = await request.Content!.ReadFromJsonAsync<JsonElement>(cancellationToken);
                Assert.That(body.GetProperty("customerId").GetGuid(), Is.EqualTo(config.Seed.CustomerId));
                Assert.That(body.GetProperty("vehicleId").GetGuid(), Is.EqualTo(config.Seed.VehicleId));
                return TestGateway.Json(HttpStatusCode.Created, new { id = openedOrderId });
            }

            Assert.That(request.Method, Is.EqualTo(HttpMethod.Get));
            Assert.That(request.RequestUri!.AbsolutePath, Is.EqualTo($"/hom/Orders/{openedOrderId:D}/status"));
            Assert.That(request.Headers.Authorization?.Parameter, Is.EqualTo("local-customer"));
            return TestGateway.Json(HttpStatusCode.OK, new { id = openedOrderId, status = "Received" });
        });
        scenario.Start(config, new HttpClient(gateway));
    }

    [When("o mecânico abre uma nova OS para o cliente e o veículo")]
    public Task AbrirOrdemAsync() => scenario.OpenOrderAsync();
}

[Binding]
public sealed class ConsultaDaOsSteps(OrderScenario scenario)
{
    [Then("o cliente consulta a mesma OS em {string}")]
    public async Task ConsultarOrdemAsync(string estado)
    {
        var id = scenario.OrderId;
        var status = await new EffectWait().UntilAsync(id, estado,
            token => scenario.Gateway.ReadStatusAsync(id, GatewayProfile.Customer, token),
            current => current == estado, current => current);
        Assert.That(status, Is.EqualTo(estado));
    }
}
