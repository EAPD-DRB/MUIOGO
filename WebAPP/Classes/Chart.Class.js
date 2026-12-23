export class Chart {
    static RESChart($div, model){

        let linkData = {
            arrowlen: 20,
            source: model.source,
            target: model.target,
            value:  model.value,
            label:  model.labelLink,
        }
        if(model.settings.Colors){
            linkData.color = model.colorLink;
        }

        var data = [{
            type: "sankey",
            arrangement: "fixed",
            orientation: "h",
            valueformat: ".0f",
            valuesuffix: "",
            node: {
                pad: 20,
                thickness: 20,
                line: { color: "#555c77", width: 2 },
                label: model.label,
                color: model.color
            },
            link: linkData
        }];        
        var layout = {
            title: "",
            showlegend: true,
            //width: 1118,
            height: model.height,
            //autozise: true,
            font: {
                size: 12
            },
        }
        
        Plotly.react($div, data, layout)
    }

    static SankeyChart($div, model){

        var data = [{
            type: "sankey",
            //arrangement: "snap",
            orientation: "h",
            valueformat: ".0f",
            valuesuffix: "",
            node: {
              pad: 15,
              thickness: 30,
              line: {
                color: "black",
                width: 0.5
              },
                label: model.label,
                color: model.color
            },
          
            link: {
                source: model.source[model.sc][model.year],
                target: model.target[model.sc][model.year],
                value:  model.value[model.sc][model.year],
                label:  model.labelLink[model.sc][model.year]
            }
        }];

        var layout = {
            title: "",
            showlegend: true,
            font: {
                size: 12
            }
        }
        
        Plotly.react($div, data, layout)
    }
}
