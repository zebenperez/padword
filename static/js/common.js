function setWait() { $("body").addClass("loading"); }
function unsetWait() { $("body").removeClass("loading"); }

function ajaxGet(url, datas, target, modal_target)
{
    setWait();
    $.ajax({
        url : url,
        type : 'GET',
        data : datas,
        cache : false,
        dataType : 'html',
        beforeSend : function(){},
        success : function(data){
            if (modal_target != "")
            {
                if (data != "")
                {
                    $('#'+modal_target+"-body").html(data);
                    $('#'+modal_target).modal('show');
                }
            }
            else
                if (target != "")
                    $('#'+target).html(data);
        },
        error : function(e){alert("Error: "+e.responseText);},
        complete : function(){unsetWait();}
        //complete : function(){$("body").css("cursor", "default"); $("body").removeClass("loading-");}
    });
};

function ajaxPost(url, datas, target, modal_target)
{
    setWait();
    $.ajax({
        url : url,
        type : 'POST',
        data : datas,
        cache : false,
        dataType : 'html',
        beforeSend : function(){},
        success : function(data){
            if (modal_target != "")
            {
                if (data != "")
                {
                    $('#'+modal_target+"-body").html(data);
                    $('#'+modal_target).modal('show');
                }
            }
            else if (target != "")
                $('#'+target).html(data);
        },
        error : function(e){alert("Error: "+e.responseText);},
        complete : function(){unsetWait();}
    });
};

function ajaxGetMute(url, datas, target, modal_target)
{
    $.ajax({
        url : url,
        type : 'GET',
        data : datas,
        cache : false,
        dataType : 'html',
        beforeSend : function(){},
        success : function(data){
            if (modal_target != "")
            {
                if (data != "")
                {
                    $('#'+modal_target+"-body").html(data);
                    $('#'+modal_target).modal('show');
                }
            }
            else
                if (target != "")
                    $('#'+target).html(data);
        },
        error : function(e){alert("Error: "+e.responseText);},
        complete : function(){unsetWait();}
        //complete : function(){$("body").css("cursor", "default"); $("body").removeClass("loading-");}
    });
};

function ajaxGetAppend(url, datas, target, modal_target)
{
    //$("body").css("cursor", "progress");
    setWait();
    $.ajax({
        url : url,
        type : 'GET',
        data : datas,
        cache : false,
        dataType : 'html',
        beforeSend : function(){},
        success : function(data){
            if (modal_target != "")
            {
                $('#'+modal_target+"-body").append(data);
                $('#'+modal_target).modal('show');
            }
            else
                if (target != "")
                    $('#'+target).append(data);
        },
        error : function(e){alert("Error: "+e.responseText);},
        complete : function(){unsetWait();}
        //complete : function(){$("body").css("cursor", "default");}
    });
};

function ajaxGetAutosave(url, datas, target)
{
    $("body").css("cursor", "progress");
    $.ajax({
        url : url,
        type : 'GET',
        data : datas,
        dataType : 'html',
        cache : false,
        beforeSend : function(){},
        success : function(data){
            $("#"+target).html(data).show().fadeTo(5000, 500).slideUp(500, function(){
                $("#"+target).slideUp(500);
            });
        },
        error : function(e){alert("Error: "+e.responseText);},
        complete : function(){$("body").css("cursor", "default");}
    }); 
};

function ajaxGetEnabled(url, datas, target, modal_target, obj)
{
    $("body").css("cursor", "progress");
    $.ajax({
        url : url,
        type : 'GET',
        data : datas,
        cache : false,
        dataType : 'html',
        beforeSend : function(){},
        success : function(data){
            if (modal_target != "")
            {
                if (data != "")
                {
                    $('#'+modal_target+"-body").html(data);
                    $('#'+modal_target).modal('show');
                }
            }
            else
                if (target != "")
                    $('#'+target).html(data);
            obj.prop("disabled", "")
        },
        error : function(e){alert("Error: "+e.responseText);},
        complete : function(){$("body").css("cursor", "default");}
    });
};


function ajaxPostAutosave(url, datas, target)
{
    $("body").css("cursor", "progress");
    $.ajax({
        url : url,
        type : 'POST',
        data : datas,
        dataType : 'html',
        cache : false,
        beforeSend : function(){},
        success : function(data){
            $("#"+target).html(data).show().fadeTo(5000, 500).slideUp(500, function(){
                $("#"+target).slideUp(500);
            });
        },
        error : function(e){alert("Error: "+e.responseText);},
        complete : function(){$("body").css("cursor", "default");}
    }); 
};


function autoSearch(obj, num_rows=0)
{
    url = obj.data("url");
    target = obj.data("target");
    datas = {'num_rows': num_rows,};
    if (obj.data("related"))
    {
        related = obj.data("related").split(",");
        for(i in related)
        {
            key = $("#"+related[i]).attr('name');
            value = $("#"+related[i]).val();
            datas[key] = value;
        }
    }
    if (obj.data("append"))
        ajaxGetAppend(url, datas, target, '');
    else
        ajaxGet(url, datas, target, '');
}

function copyProjectUuid(uuid) {
    if (navigator.clipboard && window.isSecureContext) {
        return navigator.clipboard.writeText(uuid);
    }
    var temporaryInput = document.createElement('textarea');
    temporaryInput.value = uuid;
    temporaryInput.setAttribute('readonly', '');
    temporaryInput.style.position = 'fixed';
    temporaryInput.style.opacity = '0';
    document.body.appendChild(temporaryInput);
    temporaryInput.select();
    document.execCommand('copy');
    document.body.removeChild(temporaryInput);
    return Promise.resolve();
}

function showProjectUuidModal(uuid) {
    var modal = document.getElementById('project-uuid-modal');
    if (!modal) {
        modal = document.createElement('div');
        modal.id = 'project-uuid-modal';
        modal.className = 'modal fade';
        modal.tabIndex = -1;
        modal.innerHTML = '<div class="modal-dialog"><div class="modal-content">'
            + '<div class="modal-header"><h5 class="modal-title">UUID del proyecto</h5>'
            + '<button type="button" class="btn-close" data-bs-dismiss="modal"></button></div>'
            + '<div class="modal-body"><input id="project-uuid-value" class="form-control" readonly></div>'
            + '<div class="modal-footer"><span id="project-uuid-copy-status" class="me-auto text-success"></span>'
            + '<button type="button" id="project-uuid-copy-button" class="btn btn-primary">Copiar</button>'
            + '<button type="button" class="btn btn-secondary" data-bs-dismiss="modal">Cerrar</button>'
            + '</div></div></div>';
        document.body.appendChild(modal);
    }
    var input = modal.querySelector('#project-uuid-value');
    var status = modal.querySelector('#project-uuid-copy-status');
    input.value = uuid;
    status.textContent = '';
    status.className = 'me-auto text-success';
    modal.querySelector('#project-uuid-copy-button').onclick = function () {
        copyProjectUuid(input.value).then(function () {
            status.textContent = 'UUID copiado';
        }).catch(function () {
            status.textContent = 'No se ha podido copiar';
            status.className = 'me-auto text-danger';
        });
    };
    if (window.bootstrap && window.bootstrap.Modal) {
        var modalInstance = window.bootstrap.Modal.getInstance(modal);
        if (!modalInstance) {
            modalInstance = new window.bootstrap.Modal(modal);
        }
        modalInstance.show();
    } else {
        $(modal).modal('show');
    }
}

function uploadObjFile(obj, url, target, obj_id, field, token)
{
    var data = new FormData();
    data.append("file", obj[0].files[0]);
    data.append('obj_id', obj_id);
    data.append('field', field);
    data.append("csrfmiddlewaretoken", token);

    $.ajax({
        url: url,
        data: data,
        cache: false,
        contentType: false,
        processData: false,
        type: 'post',
        success: function (data) {
            $('#'+target).html(data);
            //$('#'+target).trigger('create');
        },
        error : function(e){alert("Error: "+e.responseText);},
    });
}

function submitForm(frm, target)
{
    setWait();
    $.ajax({
        url: frm.attr('action'),
        type: frm.attr('method'),
        data: frm.serialize(),
        success: function (data) {
            $('#'+target).html(data);
        },
        error: function (data) { alert("Error: "+data.responseText); },
        complete : function(){unsetWait();}
        //complete : function(){$("body").css("cursor", "default");}
    });
}

function closeWin(divName)
{
    setTimeout(function(){
        $(divName).fadeOut('slow');
        setTimeout(function(){
            //window.history.back();
            history.go(-1);
            window.close();
        }, 300);
    }, 2000);
    return false;
}

function closeModal(divName)
{
    setTimeout(function(){
        $(divName).modal('hide');
        setTimeout(function(){
            $('body').removeClass('modal-open');
            $('.modal-backdrop').remove();
        }, 100);
    }, 200);
    return false;
}

function validateField(field)
{
    msg_id = "#" + field.attr("id") + "__msg";
    if (field[0].checkValidity())
    {
        $(msg_id).html("");
        field.removeClass("invalid");
        return true;
    }
    else
    {
        $(msg_id).html("this field is required");
        field.removeClass("valid").addClass("invalid");
        return false;
    }
}

function validateFields(validate_class)
{
    valid = true;
    $("."+validate_class).each(function(){
        if ($(this).data("check"))
        {
            if (!$(this)[0].checkValidity() && !$("#"+$(this).data("check"))[0].checkValidity())
            {
                valid = false;
                validateField($(this));
                validateField($("#"+$(this).data("check")));
            }
        }
        else
            if (!validateField($(this)))
                valid = false;
    });
    return valid;
}

function validateCheckIn()
{
    var ini_date = $("#check_in").val();
    var ini_time = $("#check_in_time").val();
    var end_date = $("#check_out").val();
    var end_time = $("#check_out_time").val();
    var ini = new Date(ini_date+"T"+ini_time)
    var end = new Date(end_date+"T"+end_time)
    if (end < ini)
    {
        $("#check_out__msg").html("This date must be greater than check in");
        field.removeClass("valid").addClass("invalid");
        return false;
    }
    return true;
}

function pushHistory(url) { history.pushState({}, 'main', window.location.href); }

function showAlert(body, close) {
    var text="<p>"+body+"</p><div class='text-end'><button type='button' class='btn btn-marine' data-bs-dismiss='modal'>"+close+"</button></div>";
    $('#common-modal-body').html(text);
    $('#common-modal').modal('show');
}

function getPercent(total, percent){
    let t = parseFloat(total.replace(",", "."));
    let p = parseFloat(percent.replace(",", "."));
    let res =  t - (t * (p / 100));
    return Math.round(res * 100) / 100;
}

function startInactivityTimer(options = {}) {
    const timeoutSeconds = options.timeoutSeconds || 30;
    const displaySelector = options.displaySelector || null;
    const onTimeout = options.onTimeout || function() { location.reload(); };

    let remaining = timeoutSeconds;
    function updateDisplay() { if (displaySelector) { $(displaySelector).text(remaining); } }
    function resetTimer() { remaining = timeoutSeconds; updateDisplay(); }
    setInterval(function() {
        remaining--;
        updateDisplay();
        if (remaining <= 0) { onTimeout(); }
    }, 1000);
    $(document).on('mousemove mousedown click scroll keypress touchstart', resetTimer);
    updateDisplay();
}

$(document).ready(()=>{
    $("body").on("click", ".project-uuid-copy", function(e){
        e.preventDefault();
        showProjectUuidModal($(this).data('project-uuid'));
    });
    $("body").on("keyup", ".autosearch:not(.autosearch-manager-admin)", function(e){
        var obj = $(this);
        setTimeout(function(){
            autoSearch(obj);
        }, 2000);
        e.preventDefault();
    });

    $("body").on("change", ".autosearch_change", function(e){
        var obj = $(this);
        autoSearch(obj);
        e.preventDefault();
    });

    $("body").on("click", ".ark", function(e){
        var obj = $(this);
        if (obj.hasClass("lock-schedule-save")) {
            var scheduleTime = obj.data("time") === "-1" ? "-1" : $("#time").val();
            if (!scheduleTime) {
                alert("Selecciona una hora antes de guardar la programación.");
                e.preventDefault();
                e.stopImmediatePropagation();
                return false;
            }
            obj.data("time", scheduleTime);
        }
        if (((obj.data("confirm")) && confirm(obj.data("confirm"))) || !(obj.data("confirm")))
        {
            url = obj.data("url");
            var target = "";
            var target_modal = "";
            if (obj.data("target"))
                target = obj.data("target");
            if (obj.data("target-modal"))
                target_modal = obj.data("target-modal");

            var datas = {};
            var args = obj.data();
            for(var i in args)
                if (i != "url" && i != "method" && i != "csrfToken")
                    datas[i] = args[i]
            if (obj.data("method") == "post")
            {
                datas["csrfmiddlewaretoken"] = obj.data("csrf-token");
                ajaxPost(url, datas, target, target_modal);
            }
            else
                ajaxGet(url, datas, target, target_modal);
            if (obj.data("show"))
                $("#" + obj.data("show")).show();
            if (obj.data("hide"))
                $("#" + obj.data("hide")).hide();
            if (obj.data("remove"))
                $("#" + obj.data("remove")).remove();

            e.preventDefault();
            e.stopImmediatePropagation();
        }
    });

    $("body").on("click", ".ark-append", function(e){
        var obj = $(this);
        if (((obj.data("confirm")) && confirm(obj.data("confirm"))) || !(obj.data("confirm")))
        {
            url = obj.data("url");
            var target = "";
            var target_modal = "";
            if (obj.data("target"))
                target = obj.data("target");
            if (obj.data("target-modal"))
                target_modal = obj.data("target-modal");

            var datas = {};
            var args = obj.data();
            for(var i in args)
                if (i != "url")
                    datas[i] = args[i]
            ajaxGetAppend(url, datas, target, target_modal);
            if (obj.data("show"))
                $("#" + obj.data("show")).show();
            e.preventDefault();
        }
    });

    $("body").on("click", ".ark-append-page", function(e){
        var obj = $(this);
        if (((obj.data("confirm")) && confirm(obj.data("confirm"))) || !(obj.data("confirm")))
        {
            url = obj.data("url");
            var target = "";
            var target_modal = "";
            if (obj.data("target"))
                target = obj.data("target");
            if (obj.data("target-modal"))
                target_modal = obj.data("target-modal");

            var page = parseInt(obj.data("page"));
            obj.data("page", page+1);

            var datas = {};
            var args = obj.data();
            for(var i in args)
                if (i != "url")
                    datas[i] = args[i]
            if (obj.data("related"))
            {
                related = obj.data("related").split(",");
                for(i in related)
                {
                    key = $("#"+related[i]).attr('name');
                    value = $("#"+related[i]).val();
                    datas[key] = value;
                }
            }
            ajaxGetAppend(url, datas, target, target_modal);
            if (obj.data("show"))
                $("#" + obj.data("show")).show();
            e.preventDefault();
        }
    });

    $("body").on("click", ".ark-disabled", function(e){
        var obj = $(this);
        if (((obj.data("confirm")) && confirm(obj.data("confirm"))) || !(obj.data("confirm")))
        {
            obj.prop("disabled", "disabled");
            url = obj.data("url");
            var target = "";
            var target_modal = "";
            if (obj.data("target"))
                target = obj.data("target");
            if (obj.data("target-modal"))
                target_modal = obj.data("target-modal");

            var datas = {};
            var args = obj.data();
            for(var i in args)
                if (i != "url")
                    datas[i] = args[i]
            ajaxGetEnabled(url, datas, target, target_modal, obj);
            if (obj.data("show"))
                $("#" + obj.data("show")).show();
            if (obj.data("hide"))
                $("#" + obj.data("hide")).hide();

            e.preventDefault();
            e.stopImmediatePropagation();
        }
    });

    $("body").on("change", ".ark_change", function(e){
        var obj = $(this);
        if (((obj.data("confirm")) && confirm(obj.data("confirm"))) || !(obj.data("confirm")))
        {
            var url = obj.data("url");
            var value = obj.val();
            var target = "";
            var target_modal = "";
            if (obj.data("target"))
                target = obj.data("target");
            if (obj.data("target-modal"))
                target_modal = obj.data("target-modal");

            var datas = {'value': value};
            var args = obj.data();
            for(var i in args)
                if (i != "url" && i != "method" && i != "csrfToken")
                    datas[i] = args[i]
            if (obj.data("method") == "post") {
                datas["csrfmiddlewaretoken"] = obj.data("csrf-token");
                ajaxPost(url, datas, target, target_modal);
            } else {
                ajaxGet(url, datas, target, target_modal);
            }

            if (obj.data("clear"))
                clearHtml($("#" + obj.data("clear")));
            e.preventDefault();
        }
    });

    $("body").on("focusout", ".ark_focusout", function(e){
        var obj = $(this);
        if (((obj.data("confirm")) && confirm(obj.data("confirm"))) || !(obj.data("confirm")))
        {
            var url = obj.data("url");
            var value = obj.val();
            var target = "";
            var target_modal = "";
            if (obj.data("target"))
                target = obj.data("target");
            if (obj.data("target-modal"))
                target_modal = obj.data("target-modal");

            var datas = {'value': value};
            var args = obj.data();
            for(var i in args)
                if (i != "url")
                    datas[i] = args[i]
            ajaxGet(url, datas, target, target_modal);

            if (obj.data("clear"))
                clearHtml($("#" + obj.data("clear")));
            e.preventDefault();
        }
    });


    $("body").on("click", ".ark-validate", function(e){
        var obj = $(this);
        var validate_check_in = true;
        if (obj.data("check_in"))
            validate_check_in = validateCheckIn();
        if (validateFields(obj.data("validate")) && validate_check_in)
        {
            url = obj.data("url");
            var target = "";
            var target_modal = "";
            if (obj.data("target"))
                target = obj.data("target");
            if (obj.data("target-modal"))
                target_modal = obj.data("target-modal");

            var datas = {};
            var args = obj.data();
            for(var i in args)
                if (i != "url")
                    datas[i] = args[i]
            ajaxGet(url, datas, target, target_modal);
            if (obj.data("show"))
                $("#" + obj.data("show")).show();

            closeModal("#"+obj.data("modal"));
            e.preventDefault();
            e.stopImmediatePropagation();
        }
    });

    $("body").on("click", ".ark_new_obj", function(e){
        var obj = $(this);
        if (((obj.data("confirm")) && confirm(obj.data("confirm"))) || !(obj.data("confirm")))
        {
            url_save = obj.data("url-save");
            model_name = obj.data("model-name");
            args_save = obj.data("args-save").split(",");
            data_save = {"model_name": model_name}
            for(var i in args_save)
            {
                field = $("#"+args_save[i]);
                value = field.val();
                if (field.data("bool"))
                    if (field.is(':checked'))
                        value = "True";
                    else
                        value = "False";

                data_save["field_"+field.attr("name")] = value;
                //data_save["field_"+args_save[i]] = value;
            }

            ajaxGet(url_save, data_save, "", "");

            setTimeout(function(){
                url = obj.data("url");
                var target = obj.data("target") ? obj.data("target") : "";
                var target_modal = obj.data("target-modal") ? obj.data("target-modal") : "";

                var datas = {};
                var args = obj.data();
                for(var i in args)
                    if (i != "url")
                        datas[i] = args[i]
                ajaxGet(url, datas, target, target_modal);
                if (obj.data("show"))
                    $("#" + obj.data("show")).show();
                if (obj.data("hide"))
                    $("#" + obj.data("hide")).hide();
            }, 1000);


            e.preventDefault();
            e.stopImmediatePropagation();
        }
    });

    $("body").on("change", ".autosave", function(e){
        var obj = $(this);
        msg_id = "#" + obj.attr("id") + "__msg";
        if (obj[0].checkValidity())
        {
            $(msg_id).html("");
            obj.removeClass("invalid");
        }
        else
        {
            $(msg_id).html(obj.attr("title"));
            obj.removeClass("valid").addClass("invalid");
            return false;
        }

        model_name = obj.data("model-name");
        obj_id = obj.data("obj-id");
        url = obj.data("url");
        target = obj.data("target");
        field = obj.attr("name");
        if (obj.data("ref-field"))
            ref_field = obj.data("ref-field");
        else
            ref_field = "pk";

        if (obj.data("bool"))
            if (obj.data("bool") == "False")
                if (obj.is(':checked'))
                    value = "False";
                else
                    value = "True";
            else
                if (obj.is(':checked'))
                    value = "True";
                else
                    value = "False";
        else
            value = obj.val();

        datas = {'model_name': model_name, 'obj_id': obj_id, 'field': field, 'value': value, "ref_field":ref_field};
        if (obj.data('lang'))
            datas['lang'] = obj.data('lang');
        ajaxGetAutosave(url, datas, target);
        e.preventDefault();
    });

    $("body").on("change", ".autosavepost", function(e){
        var obj = $(this);
        msg_id = "#" + obj.attr("id") + "__msg";
        if (obj[0].checkValidity())
        {
            $(msg_id).html("");
            obj.removeClass("invalid");
        }
        else
        {
            $(msg_id).html(obj.attr("title"));
            obj.removeClass("valid").addClass("invalid");
        }

        model_name = obj.data("model-name");
        obj_id = obj.data("obj-id");
        url = obj.data("url");
        target = obj.data("target");
        field = obj.attr("name");
        if (obj.data("ref-field"))
            ref_field = obj.data("ref-field");
        else
            ref_field = "pk";

        if (obj.data("bool"))
            if (obj.is(':checked'))
                value = "True";
            else
                value = "False";
        else
            value = obj.val();

        datas = {'model_name': model_name, 'obj_id': obj_id, 'field': field, 'value': value, "ref_field":ref_field};
        if (obj.data('lang'))
            datas['lang'] = obj.data('lang');
        datas['csrfmiddlewaretoken'] = obj.data('csrf-token');
        ajaxPostAutosave(url, datas, target);
        e.preventDefault();
    });

    $("body").on("click", ".autoremove", function(e){
        e.preventDefault();
        const button = $(this);
        if (!confirm(button.data("confirm") || "¿Quiere borrar este elemento?")) return;

        const showError = function() { alert("No se pudo borrar el elemento."); };
        $.ajax({
            url: button.data("url"),
            type: 'POST',
            data: {
                model_name: button.data("model-name"),
                obj_id: button.data("obj-id"),
                csrfmiddlewaretoken: button.data("csrf-token")
            },
            success: function(data, textStatus, response) {
                if (response.status !== 204) {
                    showError();
                    return;
                }
                $(document.getElementById(button.data("target"))).remove();
                if (button.data("hide")) $(document.getElementById(button.data("hide"))).hide();
            },
            error: showError
        });
    });

    $("body").on("change", ".upload", function(e){
        var obj = $(this);
        var url = obj.data("url");
        var target = obj.data("target");
        var obj_id = obj.data("obj-id");
        var field = "";
        if (obj.data("field"))
            field = obj.data("field");
        var token = obj.data("csrf-token");
        uploadObjFile(obj, url, target, obj_id, field, token);
        e.preventDefault();
    });

    $("body").on("click", ".saveform", function(e){
        var obj = $(this);
        if (((obj.data("confirm")) && confirm(obj.data("confirm"))) || !(obj.data("confirm")))
        {
            form_id = $(this).data("form");
            frm = $('#'+form_id);
            target = $(this).data("target");
            submitForm(frm, target);
            if (obj.data("update"))
                $("#"+obj.data("update")).html($("#"+obj.data("update-val")).val())
            e.preventDefault();
        }
    });

    $("body").on("keyup", ".autocomplete", function(e){
        url = $(this).data("url");
        target = $(this).data("target");
        obj_id = $(this).data("obj_id");
        value = $(this).val()
        datas = {'obj_id': obj_id, 'value': value};
        ajaxGet(url, datas, target, '');
        if ($(this).data("show"))
            $("#" + $(this).data("show")).show();
        e.preventDefault();
    });

    $("body").on("keypress", ".ark_intro", function(e){
        var obj = $(this);
        if(e.which == 13) {
            url = obj.data("url");
            target = obj.data("target");
            value = obj.val();

            var datas = {};
            var args = obj.data();
            for(var i in args)
                if (i != "url")
                    datas[i] = args[i]
            datas['value'] = value;
            ajaxGet(url, datas, target, '');
            obj.val("");
            e.preventDefault();
        }
    });

    $("body").on("click", ".toggle-editor", function(e){
        var editor = $(this).data("editor");
        var source = $(this).data("source");
        $("#editor").toggle();
        $("#source").toggle();
        $(".ql-toolbar").toggle();
        if ($(this).html().indexOf("html") == -1)
            $(this).html("html");
        else
            $(this).html("editor");
        e.preventDefault();
    });

    $("body").on("click", ".toggle-btn", function(e){
        var obj = $(this);
        var target = obj.data("target");
        var text = obj.data("text");
        var textAlt = obj.data("text-alt");

        $("#"+target).slideToggle();
        if (obj.data("id-change")) {
            var change_obj = $("#"+obj.data("id-change"));
            change_obj.html(change_obj.html() == textAlt ? text : textAlt);
        } else
            obj.html(obj.html() == textAlt ? text : textAlt);
        if (obj.data("set-focus"))
            $("#"+obj.data("set-focus")).focus()
    });

    $("body").on("click", ".toggle-tags", function(e){
        var class_name = $(this).data("class-name");
        if ($(this).is(":checked"))
        {
            $("."+class_name).prop("disabled", true);
            $(this).prop("disabled", false);
        }
        else
            $("."+class_name).prop("disabled", false);
    });

    $("body").on("click", ".copy-to-clipboard", function(e){
        var answer = $("#"+$(this).data("answer"));
        $("#"+$(this).data("src")).select();

        try {
            var ok = document.execCommand('copy');
            if (ok) answer.html('Copied!');
            else    answer.html('Unable to copy!');
        } catch (err) { answer.html('Unsupported Browser!'); }
    });

    $("body").on("click", ".generate-random", function(e){
        var obj = $(this);
        if (((obj.data("confirm")) && confirm(obj.data("confirm"))) || !(obj.data("confirm")))
        {
            var lon = $(this).data("longitude");
            var target = $(this).data("target");
            var str = ""
            for (var i=0; i < lon; i++)
                str += Math.floor(Math.random() * 6);
            $("#"+target).val(str).change();
        }
    });

    $("body").on("change", ".set-hidden", function(e){
        var obj = $(this);
        var id = obj.data("id");
        if (obj.is(':checkbox'))
            if (obj.is(':checked'))
                $(`#${id}`).val('on');
            else
                $(`#${id}`).val('');
        else
            $(`#${id}`).val(obj.val());
        e.preventDefault();
    });


    /*async function scanNFC(id, url, target, fi_id, {signal} = {}) {
        var container = $(`#${id}`);
        try {
            const ndef = new NDEFReader();
            ndef
              .scan()
              .then(() => {
                console.log("Scan started successfully.");
                ndef.onreadingerror = (event) => {
                    container.html("Argh! Cannot read data from the NFC tag. Try another one?");
                };
                ndef.onreading = (event) => {
                    const message = event.message;
                            const decoder = new TextDecoder();
                            for (const record of message.records) {
                                //record = message.records[message.records.length-1];
                                const val = decoder.decode(record.data);
                                alert("--1--:"+val);
                                val_arr = val.split(",");
                                //container.html(`Su tarjeta es:    ${val_arr[0]}`);
                                $(`#${id}-wait`).hide();
                                $(`#${id}-readed`).show();
                                $(`#${id}-card-number`).html(val_arr[0]);
                                //ajaxGet(url, {'guest_uuid': guest_uuid, 'value': val_arr[0]}, `${id}-readed`, '');
                                //$("#"+target).html("<i class='fas fa-spinner'></i>");
                                $('#'+target).html("<i class='fas fa-spinner fa-spin'></i>");
                                ajaxGet(url, {'obj_id': fi_id, 'value': val_arr[0]}, target, '');
                                //container.html(`Band readed: ${val_arr[0]}`);
                                container.hide();
                            }

                };
              })
              .catch((error) => {
                console.log(`Error! Scan failed to start: ${error}.`);
              });

        return;
    }*/

    //async function scanNFC(id, url, guest_uuid, {signal} = {}) {
    async function scanNFC(id, url, target, fi_id, ac) {
        var container = $(`#${id}`);
        try {
            const ndef = new NDEFReader();
            await ndef.scan({ signal: ac.signal });
            //container.html("> Scan started");

            ndef.addEventListener("readingerror", () => {
                container.html("Argh! Cannot read data from the NFC tag. Try another one?");
            });

            ndef.addEventListener("reading", ({ message, serialNumber }) => {
                const decoder = new TextDecoder();
                for (const record of message.records) {
                    //record = message.records[message.records.length-1];
                    const val = decoder.decode(record.data);
                    //alert("--1--:"+val);
                    val_arr = val.split(",");
                    //container.html(`Su tarjeta es:    ${val_arr[0]}`);
                    $(`#${id}-wait`).hide();
                    $(`#${id}-readed`).show();
                    $(`#${id}-card-number`).html(val_arr[0]);
                    //ajaxGet(url, {'guest_uuid': guest_uuid, 'value': val_arr[0]}, `${id}-readed`, '');
                    //$("#"+target).html("<i class='fas fa-spinner'></i>");
                    $('#'+target).html("<i class='fas fa-spinner fa-spin'></i>");
                    ajaxGet(url, {'obj_id': fi_id, 'value': val_arr[0]}, target, '');
                    //container.html(`Band readed: ${val_arr[0]}`);
                    container.hide();
                }
            });
        } catch (e) {
            //alert(e);
            if(e.name !== 'AbortError') throw e;
            container.html("Argh! " + error);
        }
        return;
    }

    $("body").on("click", ".scan-nfc", function(e) {
        var id = $(this).data("scan-container");
        var url = $(this).data("scan-url");
        var target = $(this).data("scan-target");
        //var guest_uuid = $(this).data("guest-uuid");
        var fi_id = $(this).data("obj_id");
        const ac = new AbortController();

        $(this).prop("disabled", "disabled");
        $(`#${id}`).show();
        //scanNFC(id, url, guest_uuid, {signal: ac.signal});
        scanNFC(id, url, target, fi_id, ac);
        setTimeout(() => {ac.abort(); $(`#${id}-wait`).hide();}, 10000);
        ac.signal.onabort = event => {$(this).prop("disabled", "");};
    });

    async function scanNFCPay(id, url, target, obj_id, amount, {signal} = {}) {
        var container = $(`#${id}`);
        try {
            const ndef = new NDEFReader(signal);
            await ndef.scan();

            ndef.addEventListener("readingerror", () => {
                container.html("Argh! Cannot read data from the NFC tag. Try another one?");
            });

            ndef.addEventListener("reading", ({ message, serialNumber }) => {
                const decoder = new TextDecoder();
                for (const record of message.records) {
                    const val = decoder.decode(record.data);
                    //alert("--1--:"+val);
                    val_arr = val.split(",");
                    $(`#${id}-wait`).hide();
                    $(`#${id}-readed`).show();
                    $(`#${id}-card-number`).html(val_arr[0]);
                    $('#'+target).html("<i class='fas fa-spinner fa-spin'></i>");
                    ajaxGet(url, {'obj_id': obj_id, 'value': val_arr[0], 'amount': amount}, target, '');
                    container.hide();
                }
            });
        } catch (e) {
            //alert(e);
            if(e.name !== 'AbortError') throw e;
            container.html("Argh! " + error);
        }
        return;
    }

    $("body").on("click", ".scan-nfc-pay", function() {
        var id = $(this).data("scan-container");
        var url = $(this).data("scan-url");
        var target = $(this).data("scan-target");
        var obj_id = $(this).data("obj_id");
        var amount = $(this).data("amount");
        $(`#${id}`).show();
        const ac = new AbortController();
        scanNFCPay(id, url, target, obj_id, amount, {signal: ac.signal});
        ac.abort(); 
        setTimeout(() => {ac.abort(); $(`#${id}-wait`).hide();}, 20000);
    });


    $("body").on("keyup", ".sp-search", function() {
        var value = $(this).val();
        var search_class = $(this).data("search-class");
        var search_prefix = $(this).data("search-prefix");
        $("."+search_class).each(function(){
            var str = $(this).html();
            var id = $(this).data("id");
            if (str.indexOf(value) >= 0)
                $("#"+search_prefix+id).show();
            else
                $("#"+search_prefix+id).hide();
        });

    });

    $("body").on("keyup", ".tpv-search", function() {
        var value = $(this).val();
        var search_class = $(this).data("search-class");
        var search_cat = $(this).data("search-cat");
        $("."+search_cat).hide();
        $("div[id^=heading]").hide();
        if (value == "")
        {
            $('.'+search_class).show();
            $("."+search_cat).show();
            $("div[id^=heading]").show();
        }
        else
        {
            $("."+search_class).each(function(){
                var tags = $(this).data("tags");
                if (tags.toLowerCase().indexOf(value.toLowerCase()) >= 0)
                {
                    $(this).show();
                    var cat_id = $(this).data("cat");
                    $("#heading-"+cat_id).show();
                    $("#heading-mob-"+cat_id).show();
                }
                else
                    $(this).hide();
            });
        }
    });

    $("body").on("change", ".tpv-search-change", function() {
        var value = $(this).val();
        var search_class = $(this).data("search-class");
        if (value == "")
            $('.'+search_class).show();
        else
        {
            $("."+search_class).each(function(){
                console.log($(this).attr('class'));
                var tags = String($(this).data("tags"));
                console.log(tags);
                if (tags.toLowerCase().indexOf(value.toLowerCase()) >= 0)
                    $(this).show();
                else
                    $(this).hide();
            });
        }
    });

    $("body").on("keyup", ".tpv-table-search", function() {
        var value = $(this).val();
        var search_class = $(this).data("search-class");
        $("."+search_class).hide();
        if(value == "")
            $("."+search_class).show();
        else
            $("."+search_class).each(function(){
                if($(this).data("name").toUpperCase().indexOf(value.toUpperCase()) != -1)
                    $(this).show();
            });
    });

});

