/*
 * Copyright CIB software GmbH and/or licensed to CIB software GmbH
 * under one or more contributor license agreements. See the NOTICE file
 * distributed with this work for additional information regarding copyright
 * ownership. CIB software licenses this file to you under the Apache License,
 * Version 2.0; you may not use this file except in compliance with the License.
 * You may obtain a copy of the License at
 *
 *     http://www.apache.org/licenses/LICENSE-2.0
 *
 * Unless required by applicable law or agreed to in writing, software
 * distributed under the License is distributed on an "AS IS" BASIS,
 * WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
 * See the License for the specific language governing permissions and
 * limitations under the License.
 */
package org.example.bpm.getstarted.loanapproval;

import org.operaton.bpm.model.bpmn.Bpmn;
import org.operaton.bpm.model.bpmn.BpmnModelInstance;

/**
 * The loan approval process built with the fluent model API instead of a BPMN file.
 * The service task is asynchronous, so starting the process creates a job.
 */
public final class LoanApprovalModel {

  public static final String PROCESS_KEY = "loanApprovalAsync";

  private LoanApprovalModel() {
  }

  public static BpmnModelInstance create() {
    return Bpmn.createExecutableProcess(PROCESS_KEY)
        .name("Loan Approval (asynchronous)")
        .operatonHistoryTimeToLive(180)
        .startEvent("StartEvent_1")
        .serviceTask("ServiceTask_1")
          .name("Calculate Interest")
          .operatonAsyncBefore()
          .operatonDelegateExpression("${calculateInterestService}")
        .endEvent("EndEvent_1")
        .done();
  }
}
